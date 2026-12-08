import os
import logging

from dotenv import load_dotenv
load_dotenv()

# Get credentials from Azure Key Vault
from keyvault_config import load_keyvault_secrets
load_keyvault_secrets()

# Disable Azure VM and App Service resource detection.
os.environ["OTEL_EXPERIMENTAL_RESOURCE_DETECTORS"] = "otel"

# Disable Azure Monitor Statsbeat metadata requests.
os.environ["APPLICATIONINSIGHTS_STATSBEAT_DISABLED_ALL"] = "true"

# Disable automatic OpenTelemetry logging instrumentation.
os.environ["OTEL_PYTHON_LOGGING_AUTO_INSTRUMENTATION_ENABLED"] = "false"

from telemetry import init_telemetry
init_telemetry() # initialize before Flask or any Azure SDK imports

from summarize import analyze_lecture

import json
import tempfile
import threading
import wave
import subprocess
import requests
import re
import base64
import time
import statistics

# Remove OpenTelemetry logging handlers to prevent
# background-thread creation during Python shutdown.
root_logger = logging.getLogger()

for handler in root_logger.handlers[:]:

    if handler.__class__.__module__.startswith(
        "opentelemetry.instrumentation.logging"
    ):

        root_logger.removeHandler(handler)

        # Prevent logging.shutdown() from flushing this handler again.
        for handler_ref in logging._handlerList[:]:
            if handler_ref() is handler:
                logging._removeHandlerRef(handler_ref)




from opentelemetry import metrics, trace
from opentelemetry.trace import Status, StatusCode

from flask import Flask, request, jsonify, render_template
import azure.cognitiveservices.speech as speechsdk

# --------------------------------------------------
# 1. ENVIRONMENT CONFIGURATION
# --------------------------------------------------
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

app = Flask(__name__)

# --------------------------------------------------
# PART G: APPLICATION INSIGHTS TELEMETRY
# --------------------------------------------------

meter = metrics.get_meter("lecture-notes-assistant")

# STT metrics
stt_confidence_gauge = meter.create_gauge("stt_confidence")
stt_duration_gauge = meter.create_gauge("stt_duration_seconds")
stt_word_count_gauge = meter.create_gauge("stt_word_count")

# Language metrics
entity_count_gauge = meter.create_gauge("language_entity_count")
keyphrase_count_gauge = meter.create_gauge("language_keyphrase_count")
sentiment_gauge = meter.create_gauge("language_sentiment")

# TTS metrics
tts_char_count_gauge = meter.create_gauge("tts_char_count")

# Pipeline stage latency histograms
stage_stt_hist = meter.create_histogram("stage_stt_ms")
stage_language_hist = meter.create_histogram("stage_language_ms")
stage_tts_hist = meter.create_histogram("stage_tts_ms")

# YOUR PROJECT'S DOMAIN METRIC
key_terms_per_minute_gauge = meter.create_gauge(
    "key_terms_per_minute"
)

# Distributed tracing
tracer = trace.get_tracer("lecture-notes-assistant")

# In-memory session history
session_log = []


# Maximum upload size: 25 MB
app.config["MAX_CONTENT_LENGTH"] = 25 * 1024 * 1024

SPEECH_KEY = os.getenv("AZURE_SPEECH_KEY")
SPEECH_REGION = os.getenv("AZURE_SPEECH_REGION")

LANGUAGE_KEY = os.getenv("AZURE_LANGUAGE_KEY")
LANGUAGE_ENDPOINT = os.getenv("AZURE_LANGUAGE_ENDPOINT")

ALLOWED_EXTENSIONS = {
    "wav", "mp3", "webm", "ogg",
    "opus", "m4a", "aac"
}


# --------------------------------------------------
# PART G: TELEMETRY HELPER FUNCTIONS
# --------------------------------------------------

def timed_stage(fn, *args, **kwargs):
    """Measure the execution time of an AI pipeline stage."""

    start = time.perf_counter()

    result = fn(*args, **kwargs)

    elapsed_ms = (time.perf_counter() - start) * 1000

    return result, elapsed_ms


def emit_pipeline_metrics(
    stt_result,
    language_result,
    tts_result,
    stage_timings,
    audio_format,
    key_term_count
):
    """Record all Part G metrics and the project domain metric."""

    attrs = {
        "audio_format": audio_format,
        "language": stt_result["language"]
    }

    # STT metrics
    confidence = stt_result["confidence"]

    # Confidence can be None if Azure does not return it.
    if confidence is not None:
        stt_confidence_gauge.set(confidence, attributes=attrs)

    stt_duration_gauge.set(
        stt_result["duration_seconds"],
        attributes=attrs
    )

    stt_word_count_gauge.set(
        len(stt_result["transcript"].split()),
        attributes=attrs
    )

    # Language metrics
    entity_count_gauge.set(
        len(language_result["entities"]),
        attributes=attrs
    )

    keyphrase_count_gauge.set(
        len(language_result["key_phrases"]),
        attributes=attrs
    )

    sentiment_map = {
        "positive": 1.0,
        "neutral": 0.0,
        "negative": -1.0
    }

    sentiment_label = language_result["sentiment"]["label"]

    sentiment_gauge.set(
        sentiment_map.get(sentiment_label, 0.0),
        attributes=attrs
    )

    # TTS metrics
    tts_char_count_gauge.set(
        tts_result["char_count"],
        attributes=attrs
    )

    # Stage latency metrics
    stage_stt_hist.record(
        stage_timings["stt_ms"],
        attributes=attrs
    )

    stage_language_hist.record(
        stage_timings["language_ms"],
        attributes=attrs
    )

    stage_tts_hist.record(
        stage_timings["tts_ms"],
        attributes=attrs
    )

    # YOUR PROJECT'S DOMAIN METRIC
    duration_minutes = (
        stt_result["duration_seconds"] / 60
    )

    key_terms_per_minute = (
        key_term_count / duration_minutes
        if duration_minutes > 0 else 0
    )

    key_terms_per_minute_gauge.set(
        key_terms_per_minute,
        attributes=attrs
    )


def emit_pipeline_event(
    stt_result,
    lang_result,
    audio_format,
    success=True,
    error_stage=None,
    error_msg=None
):
    """Attach pipeline outcome information to the current span."""

    span = trace.get_current_span()

    if not span.is_recording():
        return

    if success:

        span.set_attribute(
            "event.name",
            "pipeline_completed"
        )

        span.set_attribute(
            "stt.confidence",
            stt_result["confidence"]
            if stt_result["confidence"] is not None
            else -1.0
        )

        span.set_attribute(
            "stt.language",
            stt_result["language"]
        )

        span.set_attribute(
            "entities.count",
            len(lang_result["entities"])
        )

        span.set_attribute(
            "sentiment",
            lang_result["sentiment"]["label"]
        )

        span.set_attribute(
            "audio.format",
            audio_format
        )

    else:

        span.set_attribute(
            "event.name",
            "pipeline_error"
        )

        span.set_attribute(
            "error.stage",
            error_stage or "unknown"
        )

        span.set_attribute(
            "error.message",
            error_msg or "Unknown error"
        )

        span.record_exception(
            Exception(error_msg or "Unknown error")
        )


def log_pipeline_call(
    stt_result,
    lang_result,
    timings,
    key_term_count,
    key_terms_per_minute
):
    """Save pipeline results in the in-memory session log."""

    session_log.append({
        "confidence": stt_result["confidence"],
        "language": stt_result["language"],
        "entity_count": len(lang_result["entities"]),
        "keyphrase_count": len(lang_result["key_phrases"]),
        "key_term_count": key_term_count,
        "key_terms_per_minute": key_terms_per_minute,
        "sentiment": lang_result["sentiment"]["label"],
        "stt_ms": timings["stt_ms"],
        "language_ms": timings["language_ms"],
        "tts_ms": timings["tts_ms"]
    })

# --------------------------------------------------
# HOME PAGE
# --------------------------------------------------

@app.route("/")
def home():
    return render_template("index.html")

# --------------------------------------------------
# 2. FFmpeg AVAILABILITY CHECK
# --------------------------------------------------

def check_ffmpeg():

    try:
        subprocess.run(
            ["ffmpeg", "-version"],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            check=True,
            timeout=10
        )

    except (FileNotFoundError, subprocess.CalledProcessError):
        raise RuntimeError(
            "FFmpeg is not installed or configured correctly."
        )

    except subprocess.TimeoutExpired:
        raise RuntimeError("FFmpeg availability check timed out.")


# --------------------------------------------------
# 3. AUDIO CONVERSION
# --------------------------------------------------

def convert_to_wav(input_path, output_path):
    """
    Convert audio into 16 kHz, 16-bit, mono PCM WAV.
    """

    check_ffmpeg()

    try:
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-i", input_path,
                "-vn",
                "-acodec", "pcm_s16le",
                "-ar", "16000",
                "-ac", "1",
                output_path
            ],
            check=True,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            timeout=120
        )

    except subprocess.TimeoutExpired:
        raise TimeoutError("Audio conversion timed out.")

    except subprocess.CalledProcessError as error:
        raise ValueError(
            "Invalid or unsupported audio file."
        ) from error

    # Validate converted WAV
    try:
        with wave.open(output_path, "rb") as audio:

            if audio.getnchannels() != 1:
                raise ValueError("Audio must be mono.")

            if audio.getframerate() != 16000:
                raise ValueError("Audio must be 16 kHz.")

            if audio.getsampwidth() != 2:
                raise ValueError("Audio must be 16-bit PCM.")

            if audio.getnframes() == 0:
                raise ValueError("Audio recording is empty.")

    except (wave.Error, EOFError) as error:
        raise ValueError(
            "Failed to validate converted WAV audio."
        ) from error

    return output_path


# --------------------------------------------------
# 4. AUDIO DURATION
# --------------------------------------------------

def get_audio_duration(audio_path):

    try:
        with wave.open(audio_path, "rb") as audio:

            if audio.getframerate() == 0:
                return 0.0

            duration = (
                audio.getnframes() / audio.getframerate()
            )

            return round(duration, 2)

    except (wave.Error, EOFError):
        return 0.0


# --------------------------------------------------
# 5. AZURE SPEECH-TO-TEXT
# --------------------------------------------------

def transcribe_audio(audio_path):
    """
    Transcribe audio using Azure Speech.
    """

    if not SPEECH_KEY or not SPEECH_REGION:
        raise RuntimeError(
            "Azure Speech credentials are missing."
        )

    speech_config = speechsdk.SpeechConfig(
        subscription=SPEECH_KEY,
        region=SPEECH_REGION
    )

    # Request detailed results
    speech_config.output_format = (
        speechsdk.OutputFormat.Detailed
    )

    # English recognition
    speech_config.speech_recognition_language = "en-US"

    audio_config = speechsdk.audio.AudioConfig(
        filename=audio_path
    )

    recognizer = speechsdk.SpeechRecognizer(
        speech_config=speech_config,
        audio_config=audio_config
    )

    transcript_parts = []
    words = []
    confidences = []
    errors = []

    done = threading.Event()

    # Recognition callback
    def recognized_callback(evt):

        result = evt.result

        if result.reason == speechsdk.ResultReason.RecognizedSpeech:

            if result.text:
                transcript_parts.append(result.text)

            raw_json = result.properties.get(
                speechsdk.PropertyId.SpeechServiceResponse_JsonResult
            )

            if raw_json:

                try:
                    data = json.loads(raw_json)
                    nbest = data.get("NBest", [])

                    if nbest:

                        best = nbest[0]

                        confidence = best.get("Confidence")

                        if isinstance(confidence, (int, float)):
                            confidences.append(float(confidence))

                        for item in best.get("Words", []):

                            offset = item.get("Offset", 0)
                            duration = item.get("Duration", 0)

                            words.append({
                                "word": item.get("Word", ""),
                                "offset": round(
                                    offset / 10000000, 3
                                ),
                                "duration": round(
                                    duration / 10000000, 3
                                ),
                                "confidence": item.get("Confidence")
                            })

                except (json.JSONDecodeError, TypeError, ValueError):
                    print(
                        "Could not parse detailed recognition JSON."
                    )

        elif result.reason == speechsdk.ResultReason.NoMatch:
            print("No speech recognized in this segment.")

    # Cancellation callback
    def canceled_callback(evt):

        if evt.reason == speechsdk.CancellationReason.Error:

            errors.append(
                evt.error_details or "Unknown Azure Speech error."
            )

            print(
                "Speech recognition error:",
                evt.error_details
            )

        done.set()

    # Session completion callback
    def session_stopped_callback(evt):
        done.set()

    recognizer.recognized.connect(recognized_callback)
    recognizer.canceled.connect(canceled_callback)
    recognizer.session_stopped.connect(session_stopped_callback)

    recognition_started = False

    try:

        recognizer.start_continuous_recognition_async().get()

        recognition_started = True

        if not done.wait(timeout=600):
            raise TimeoutError("Speech recognition timed out.")

    finally:

        if recognition_started:

            try:
                recognizer.stop_continuous_recognition_async().get()

            except Exception as error:
                print("Recognition cleanup warning:", str(error))

        recognizer = None
        audio_config = None

    if errors:
        raise RuntimeError(errors[0])

    transcript = " ".join(transcript_parts).strip()

    if not transcript:
        raise ValueError(
            "No speech could be recognized in this audio file."
        )

    confidence = (
        round(sum(confidences) / len(confidences), 3)
        if confidences else None
    )

    duration_seconds = get_audio_duration(audio_path)

    return {
        "transcript": transcript,
        "language": "en-US",
        "duration_seconds": duration_seconds,
        "confidence": confidence,
        "words": words
    }


# --------------------------------------------------
# 6. AZURE NEURAL TEXT-TO-SPEECH
# --------------------------------------------------

def synthesize_summary_audio(summary):
    """
    Convert a lecture summary into MP3 audio
    using Azure Neural Text-to-Speech.
    """

    if not SPEECH_KEY or not SPEECH_REGION:
        raise RuntimeError(
            "Azure Speech credentials are missing."
        )

    if not isinstance(summary, str) or not summary.strip():
        raise ValueError(
            "A valid summary is required for audio synthesis."
        )

    # Configure Azure Speech
    speech_config = speechsdk.SpeechConfig(
        subscription=SPEECH_KEY,
        region=SPEECH_REGION
    )

    # Select a Neural TTS voice
    speech_config.speech_synthesis_voice_name = (
        "en-US-JennyNeural"
    )

    # Configure MP3 output format
    speech_config.set_speech_synthesis_output_format(
        speechsdk.SpeechSynthesisOutputFormat
        .Audio16Khz32KBitRateMonoMp3
    )

    # No speaker output required
    synthesizer = speechsdk.SpeechSynthesizer(
        speech_config=speech_config,
        audio_config=None
    )

    # Generate speech
    result = synthesizer.speak_text_async(
        summary.strip()
    ).get()

    # Check synthesis result
    if result.reason == (
        speechsdk.ResultReason.SynthesizingAudioCompleted
    ):

        audio_bytes = result.audio_data

        if not audio_bytes:
            raise RuntimeError(
                "Azure TTS returned empty audio."
            )

        # Encode MP3 audio as Base64
        audio_base64 = base64.b64encode(
            audio_bytes
        ).decode("utf-8")

        return {
            "audio_base64": audio_base64,
            "mime_type": "audio/mpeg",
            "format": "MP3",
            "voice": "en-US-JennyNeural"
        }

    elif result.reason == (
        speechsdk.ResultReason.Canceled
    ):

        cancellation = result.cancellation_details

        raise RuntimeError(
            "Azure Neural TTS failed: "
            + str(cancellation.error_details)
        )

    else:
        raise RuntimeError(
            "Azure Neural TTS could not generate audio."
        )


# --------------------------------------------------
# 6. AZURE AI LANGUAGE ANALYSIS
# --------------------------------------------------

def analyze_text_feature(text, feature):
    """
    Send text to Azure AI Language for analysis.
    """

    if not LANGUAGE_KEY or not LANGUAGE_ENDPOINT:
        raise RuntimeError(
            "Azure AI Language credentials are missing."
        )

    endpoint = LANGUAGE_ENDPOINT.rstrip("/")

    url = (
        f"{endpoint}/language/:analyze-text"
        "?api-version=2024-11-01"
    )

    payload = {
        "kind": feature,
        "analysisInput": {
            "documents": [
                {
                    "id": "1",
                    "language": "en",
                    "text": text
                }
            ]
        },
        "parameters": {
            "modelVersion": "latest"
        }
    }

    headers = {
        "Ocp-Apim-Subscription-Key": LANGUAGE_KEY,
        "Content-Type": "application/json"
    }

    response = requests.post(
        url,
        headers=headers,
        json=payload,
        timeout=60
    )

    if not response.ok:
        raise RuntimeError(
            f"Azure Language {feature} failed: "
            f"{response.status_code} {response.text}"
        )

    data = response.json()

    documents = data.get(
        "results", {}
    ).get("documents", [])

    if not documents:
        raise RuntimeError(
            f"No results returned for {feature}."
        )

    return documents[0]


# --------------------------------------------------
# 7. ANALYSE TRANSCRIPT
# --------------------------------------------------

def analyze_transcript(text):
    """
    Extract key phrases, entities and sentiment.
    Return simplified, formatted JSON.
    """

    # Key phrase extraction
    key_phrases_result = analyze_text_feature(
        text,
        "KeyPhraseExtraction"
    )

    # Named entity recognition
    entities_result = analyze_text_feature(
        text,
        "EntityRecognition"
    )

    # Sentiment analysis
    sentiment_result = analyze_text_feature(
        text,
        "SentimentAnalysis"
    )

    # Format entities
    formatted_entities = []

    for entity in entities_result.get("entities", []):

        formatted_entities.append({
            "category": entity.get("category"),
            "confidence": entity.get("confidenceScore"),
            "length": entity.get("length"),
            "offset": entity.get("offset"),
            "subcategory": entity.get("subcategory"),
            "text": entity.get("text")
        })

    # Format sentiment
    sentiment = {
        "label": sentiment_result.get("sentiment"),
        "confidence_scores": sentiment_result.get(
            "confidenceScores", {}
        )
    }

    # Return structured analysis
    return {
        "entities": formatted_entities,

        "entity_linking": {
            "enabled": False,
            "message": (
                "Entity linking was not implemented "
                "because it is optional."
            )
        },

        "key_phrases": key_phrases_result.get(
            "keyPhrases", []
        ),

        "language": "en",

        "sentiment": sentiment,

        "text": text
    }


def generate_analysis_summary(analysis):
    """
    Generate a human-readable summary from Azure AI Language
    analysis results.

    Includes:
    - Key phrase count and topics
    - Overall sentiment
    - Named entity type counts
    """

    # 1. Extract key phrases
    key_phrases = analysis.get("key_phrases", [])
    phrase_count = len(key_phrases)

    if key_phrases:
        topics = ", ".join(key_phrases)
    else:
        topics = "no key topics identified"

    # 2. Extract sentiment
    sentiment = analysis.get("sentiment", {})
    sentiment_label = sentiment.get("label", "unknown")

    if sentiment_label:
        sentiment_label = sentiment_label.lower()

    # 3. Count named entity types
    entities = analysis.get("entities", [])

    entity_counts = {}

    for entity in entities:
        category = entity.get("category", "Other")

        entity_counts[category] = (
            entity_counts.get(category, 0) + 1
        )

    # Format entity summary
    if entity_counts:

        entity_summary = []

        for category, count in entity_counts.items():

            entity_type = category.lower()

            if count == 1:
                entity_summary.append(
                    f"{count} {entity_type}"
                )
            else:
                entity_summary.append(
                    f"{count} {entity_type} entities"
                )

        entity_description = ", ".join(entity_summary)

    else:
        entity_description = "no named entities detected"

    # 4. Construct human-readable summary
    summary = (
        f"Your lecture mentions {phrase_count} key topics: "
        f"{topics}. "
        f"The overall tone is {sentiment_label}. "
        f"I detected {entity_description}."
    )

    return summary


# --------------------------------------------------
# 8. LECTURE STUDY MATERIAL GENERATION
# --------------------------------------------------

def get_sentences(text):
    """Split transcript into individual sentences."""

    return [
        sentence.strip()
        for sentence in re.split(r'(?<=[.!?])\s+', text)
        if sentence.strip()
    ]


def generate_structured_notes(text, key_phrases):
    """
    Organize extracted key phrases into study notes
    using relevant sentences from the transcript.
    """

    sentences = get_sentences(text)
    notes = []

    for phrase in key_phrases:

        matching_sentences = [
            sentence for sentence in sentences
            if phrase.lower() in sentence.lower()
        ]

        if matching_sentences:

            notes.append({
                "topic": phrase,
                "details": matching_sentences[:3]
            })

    return notes


def generate_glossary(text, key_phrases):
    """
    Create a glossary of unique key terms.
    Include relevant transcript context.
    """

    sentences = get_sentences(text)
    glossary = []
    seen_terms = set()

    for phrase in key_phrases:

        normalized = phrase.strip().lower()

        if not normalized or normalized in seen_terms:
            continue

        seen_terms.add(normalized)

        matching_sentences = [
            sentence for sentence in sentences
            if normalized in sentence.lower()
        ]

        glossary.append({
            "term": phrase,
            "context": (
                matching_sentences[0]
                if matching_sentences else None
            ),
            "occurrences": len(matching_sentences)
        })

    return glossary


def generate_quiz_questions(text, key_phrases):
    """
    Generate up to three self-check questions
    using important terms and lecture sentences.
    """

    sentences = get_sentences(text)
    questions = []
    used_terms = set()

    for phrase in key_phrases:

        normalized = phrase.strip().lower()

        if normalized in used_terms:
            continue

        for sentence in sentences:

            if normalized not in sentence.lower():
                continue

            if len(sentence.split()) < 5:
                continue

            question_text = re.sub(
                re.escape(phrase),
                "________",
                sentence,
                count=1,
                flags=re.IGNORECASE
            )

            if question_text == sentence:
                continue

            questions.append({
                "question": (
                    "Complete the missing term: "
                    + question_text
                ),
                "answer": phrase
            })

            used_terms.add(normalized)
            break

        if len(questions) == 3:
            break

    return questions


def generate_lecture_summary(text, analysis):
    """
    Generate a short written summary using the most
    relevant sentences from the lecture transcript.

    This is an extractive summary, meaning it selects
    important sentences from the original transcript.
    """

    sentences = get_sentences(text)
    key_phrases = analysis.get("key_phrases", [])

    if not sentences:
        return "No lecture content was available to summarize."

    if not key_phrases:
        return " ".join(sentences[:3])

    # Score each sentence based on how many key phrases it contains
    scored_sentences = []

    for index, sentence in enumerate(sentences):

        score = sum(
            1 for phrase in key_phrases
            if phrase.lower() in sentence.lower()
        )

        scored_sentences.append({
            "sentence": sentence,
            "score": score,
            "index": index
        })

    # Select the three most relevant sentences
    top_sentences = sorted(
        scored_sentences,
        key=lambda item: (-item["score"], item["index"])
    )[:3]

    # Keep the original lecture order
    top_sentences.sort(key=lambda item: item["index"])

    summary = " ".join(
        item["sentence"] for item in top_sentences
    )

    return summary


def generate_study_materials(text, analysis):
    """
    Generate all lecture study materials,
    including a written lecture summary.
    """

    key_phrases = analysis.get("key_phrases", [])

    # Part D: Written lecture summary
    lecture_summary = generate_lecture_summary(
        text, analysis
    )

    # Structured lecture notes
    structured_notes = generate_structured_notes(
        text, key_phrases
    )

    # Key terms glossary
    glossary = generate_glossary(
        text, key_phrases
    )

    # Three self-check quiz questions
    quiz_questions = generate_quiz_questions(
        text, key_phrases
    )

    return {
        "lecture_summary": lecture_summary,
        "structured_notes": structured_notes,
        "glossary": glossary,
        "quiz_questions": quiz_questions
    }

# --------------------------------------------------
# 8. POST /ANALYZE ENDPOINT
# --------------------------------------------------

@app.route("/analyze", methods=["POST"])
def analyze():

    data = request.get_json(silent=True)

    if not isinstance(data, dict):
        return jsonify({
            "error": "A JSON request body is required."
        }), 400

    transcript = data.get("text")

    if not isinstance(transcript, str) or not transcript.strip():
        return jsonify({
            "error": "Please provide transcript text."
        }), 400

    try:

        results = analyze_transcript(transcript.strip())

        study_materials = generate_study_materials(
            transcript.strip(),
            results
        )

        results.update(study_materials)
        # Return formatted JSON directly
        return jsonify(results), 200

    except requests.RequestException as error:

        print("Language connection error:", str(error))

        return jsonify({
            "error": "Could not connect to Azure AI Language."
        }), 502

    except RuntimeError as error:

        print("Language analysis error:", str(error))

        return jsonify({
            "error": "Azure AI Language analysis failed. "
                     "Check your Language resource settings."
        }), 500


# --------------------------------------------------
# 9. POST /TRANSCRIBE ENDPOINT
# --------------------------------------------------

@app.route("/transcribe", methods=["POST"])
def transcribe():

    if "audio" not in request.files:
        return jsonify({
            "error": "No audio file uploaded. "
                     "Use the field name 'audio'."
        }), 400

    audio_file = request.files["audio"]

    if not audio_file.filename:
        return jsonify({
            "error": "Please select an audio file."
        }), 400

    extension = audio_file.filename.rsplit(".", 1)[-1].lower()

    if extension not in ALLOWED_EXTENSIONS:
        return jsonify({
            "error": "Unsupported audio format."
        }), 415

    temp_path = None
    converted_path = None

    try:

        # Save uploaded file
        with tempfile.NamedTemporaryFile(
            delete=False,
            suffix="." + extension
        ) as temp_file:

            temp_path = temp_file.name
            audio_file.save(temp_path)

        if os.path.getsize(temp_path) == 0:
            raise ValueError("Uploaded audio is empty.")

        # Create converted WAV file
        with tempfile.NamedTemporaryFile(
            delete=False,
            suffix=".wav"
        ) as wav_file:

            converted_path = wav_file.name

        convert_to_wav(temp_path, converted_path)

        # Transcribe
        result = transcribe_audio(converted_path)

        return jsonify(result), 200

    except TimeoutError as error:

        return jsonify({
            "error": str(error)
        }), 504

    except ValueError as error:

        return jsonify({
            "error": str(error)
        }), 422

    except RuntimeError as error:

        print("Transcription error:", str(error))

        return jsonify({
            "error": "Speech transcription failed. "
                     "Check FFmpeg, Azure settings and audio file."
        }), 500

    except Exception as error:

        print("Unexpected transcription error:", str(error))

        return jsonify({
            "error": "An unexpected transcription error occurred."
        }), 500

    finally:

        for path in [temp_path, converted_path]:

            if path and os.path.exists(path):

                try:
                    os.remove(path)

                except OSError as error:
                    print("Temporary file cleanup warning:", str(error))


# --------------------------------------------------
# 10. POST /PROCESS COMBINED PIPELINE
# PART G: FULL OBSERVABILITY
# --------------------------------------------------

@app.route("/process", methods=["POST"])
def process():

    temp_path = None
    converted_path = None

    audio_format = "unknown"
    error_stage = "upload"

    with tracer.start_as_current_span(
        "pipeline.process"
    ) as root_span:

        try:

            # Validate uploaded audio
            if "audio" not in request.files:
                return jsonify({
                    "error": "Please upload an audio file."
                }), 400

            audio_file = request.files["audio"]

            if not audio_file.filename:
                return jsonify({
                    "error": "No audio file selected."
                }), 400

            extension = audio_file.filename.rsplit(
                ".", 1
            )[-1].lower()

            audio_format = extension

            root_span.set_attribute(
                "audio.format", audio_format
            )

            if extension not in ALLOWED_EXTENSIONS:
                return jsonify({
                    "error": "Unsupported audio format."
                }), 415

            # Stage 1: Save and convert audio
            error_stage = "audio_conversion"

            with tempfile.NamedTemporaryFile(
                delete=False,
                suffix="." + extension
            ) as temp_file:

                temp_path = temp_file.name
                audio_file.save(temp_path)

            if os.path.getsize(temp_path) == 0:
                raise ValueError("Uploaded audio is empty.")

            with tempfile.NamedTemporaryFile(
                delete=False,
                suffix=".wav"
            ) as wav_file:

                converted_path = wav_file.name

            convert_to_wav(
                temp_path,
                converted_path
            )

            # ----------------------------------
            # STAGE 2: SPEECH TO TEXT
            # ----------------------------------

            error_stage = "speech_to_text"

            with tracer.start_as_current_span(
                "stage.speech_to_text"
            ) as stt_span:

                transcription, stt_ms = timed_stage(
                    transcribe_audio,
                    converted_path
                )

                stt_span.set_attribute(
                    "stt.confidence",
                    transcription["confidence"]
                    if transcription["confidence"] is not None
                    else -1.0
                )

                stt_span.set_attribute(
                    "stt.word_count",
                    len(transcription["transcript"].split())
                )

                stt_span.set_attribute(
                    "duration_ms",
                    stt_ms
                )

            transcript = transcription["transcript"]
            # ----------------------------------
            # AZURE LECTURE SUMMARIZATION
            # ----------------------------------
            lecture_analysis = analyze_lecture(transcript)
            azure_summary = lecture_analysis["summary"]
            action_items = lecture_analysis["action_items"]

            # ----------------------------------
            # STAGE 3: LANGUAGE ANALYSIS
            # ----------------------------------

            error_stage = "language_analysis"

            with tracer.start_as_current_span(
                "stage.language_analysis"
            ) as lang_span:

                analysis, lang_ms = timed_stage(
                    analyze_transcript,
                    transcript
                )

                lang_span.set_attribute(
                    "entity_count",
                    len(analysis["entities"])
                )

                lang_span.set_attribute(
                    "sentiment",
                    analysis["sentiment"]["label"]
                )

                lang_span.set_attribute(
                    "keyphrase_count",
                    len(analysis["key_phrases"])
                )

                lang_span.set_attribute(
                    "duration_ms",
                    lang_ms
                )

            # ----------------------------------
            # STAGE 4: GENERATE SUMMARY AND
            # STUDY MATERIALS
            # ----------------------------------

            summary = generate_analysis_summary(
                analysis
            )

            study_materials = generate_study_materials(
                transcript,
                analysis
            )

            # ----------------------------------
            # STAGE 5: TEXT TO SPEECH
            # ----------------------------------

            error_stage = "text_to_speech"

            with tracer.start_as_current_span(
                "stage.text_to_speech"
            ) as tts_span:

                summary_audio, tts_ms = timed_stage(
                    synthesize_summary_audio,
                    summary
                )

                tts_span.set_attribute(
                    "char_count",
                    len(summary)
                )

                tts_span.set_attribute(
                    "duration_ms",
                    tts_ms
                )

            # ----------------------------------
            # STAGE 6: CALCULATE DOMAIN METRIC
            # ----------------------------------

            duration_minutes = (
                transcription["duration_seconds"] / 60
            )

            unique_terms = len(
                study_materials["glossary"]
            )

            key_terms_per_minute = (
                round(unique_terms / duration_minutes, 2)
                if duration_minutes > 0 else 0
            )

            # ----------------------------------
            # STAGE 7: COLLECT TIMINGS
            # ----------------------------------

            timings = {
                "stt_ms": stt_ms,
                "language_ms": lang_ms,
                "tts_ms": tts_ms
            }

            # ----------------------------------
            # STAGE 8: EMIT ALL METRICS
            # ----------------------------------

            emit_pipeline_metrics(
                transcription,
                analysis,
                {
                    "char_count": len(summary)
                },
                timings,
                audio_format,
                unique_terms
            )

            # ----------------------------------
            # STAGE 9: RECORD PIPELINE EVENT
            # ----------------------------------

            emit_pipeline_event(
                transcription,
                analysis,
                audio_format
            )

            # ----------------------------------
            # STAGE 10: SAVE SESSION METRICS
            # ----------------------------------

            log_pipeline_call(
                transcription,
                analysis,
                timings,
                unique_terms,
                key_terms_per_minute
            )

            
            # ----------------------------------
            # STAGE 11: RETURN COMPLETE PIPELINE
            # ----------------------------------

            return jsonify({

                "transcription": transcription,

                "analysis": analysis,

                "summary": summary,

                "summary_audio": summary_audio,
                "azure_summary": azure_summary,
                "action_items": action_items,
                "study_materials": study_materials,
                "metrics": {
                    "unique_key_terms": unique_terms,

                    "audio_duration_minutes": round(
                        duration_minutes, 2
                    ),

                    "key_terms_per_minute": key_terms_per_minute,

                    "stt_ms": round(stt_ms, 2),

                    "language_ms": round(lang_ms, 2),

                    "tts_ms": round(tts_ms, 2)
                }

            }), 200

        except TimeoutError as error:

            emit_pipeline_event(
                {}, {},
                audio_format,
                success=False,
                error_stage=error_stage,
                error_msg=str(error)
            )

            root_span.set_status(
                Status(StatusCode.ERROR, str(error))
            )

            return jsonify({
                "error": str(error)
            }), 504

        except ValueError as error:

            emit_pipeline_event(
                {}, {},
                audio_format,
                success=False,
                error_stage=error_stage,
                error_msg=str(error)
            )

            root_span.set_status(
                Status(StatusCode.ERROR, str(error))
            )

            return jsonify({
                "error": str(error)
            }), 422

        except requests.RequestException as error:

            emit_pipeline_event(
                {}, {},
                audio_format,
                success=False,
                error_stage=error_stage,
                error_msg=str(error)
            )

            root_span.set_status(
                Status(StatusCode.ERROR, str(error))
            )

            print("Azure connection error:", str(error))

            return jsonify({
                "error": "Could not connect to Azure AI Language."
            }), 502

        except Exception as error:

            emit_pipeline_event(
                {}, {},
                audio_format,
                success=False,
                error_stage=error_stage,
                error_msg=str(error)
            )

            root_span.set_status(
                Status(StatusCode.ERROR, str(error))
            )

            print("Unexpected pipeline error:", str(error))

            return jsonify({
                "error": "An unexpected processing error occurred."
            }), 500

        finally:

            # Remove temporary files
            for path in [temp_path, converted_path]:

                if path and os.path.exists(path):

                    try:
                        os.remove(path)

                    except OSError as error:
                        print(
                            "Temporary file cleanup warning:",
                            str(error)
                        )

# --------------------------------------------------
# PART G: GET /TELEMETRY-SUMMARY
# --------------------------------------------------

@app.route("/telemetry-summary", methods=["GET"])
def telemetry_summary():

    if not session_log:
        return jsonify({
            "message": "No calls yet"
        }), 200

    # Collect confidence scores that are available
    confidences = [
        entry["confidence"]
        for entry in session_log
        if entry["confidence"] is not None
    ]

    # Calculate average and minimum confidence
    avg_confidence = (
        round(statistics.mean(confidences), 3)
        if confidences else None
    )

    min_confidence = (
        round(min(confidences), 3)
        if confidences else None
    )

    # Calculate 95th percentile STT latency
    sorted_stt = sorted(
        entry["stt_ms"]
        for entry in session_log
    )

    p95_index = min(
        int(len(sorted_stt) * 0.95),
        len(sorted_stt) - 1
    )

    p95_stt_ms = round(
        sorted_stt[p95_index], 1
    )

    # Calculate average domain metric
    domain_values = [
        entry["key_terms_per_minute"]
        for entry in session_log
    ]

    avg_domain_metric = round(
        statistics.mean(domain_values), 2
    )

    # Sentiment breakdown
    sentiment_breakdown = {
        sentiment: sum(
            1 for entry in session_log
            if entry["sentiment"] == sentiment
        )
        for sentiment in [
            "positive", "neutral", "negative"
        ]
    }

    return jsonify({

        "total_calls": len(session_log),

        "avg_confidence": avg_confidence,

        "min_confidence": min_confidence,

        "p95_stt_ms": p95_stt_ms,

        "avg_key_terms_per_minute": avg_domain_metric,

        "sentiment_breakdown": sentiment_breakdown,

        "calls": session_log[-10:]

    }), 200

# --------------------------------------------------
# 11. UPLOAD SIZE ERROR HANDLER
# --------------------------------------------------

@app.errorhandler(413)
def file_too_large(error):

    return jsonify({
        "error": "File too large. Maximum upload size is 25 MB."
    }), 413


# --------------------------------------------------
# 12. START FLASK APPLICATION
# --------------------------------------------------

if __name__ == "__main__":

    port = int(os.environ.get("PORT", 5000))

    app.run(
        host="0.0.0.0",
        port=port,
        debug=os.environ.get(
            "FLASK_DEBUG", "false"
        ).lower() == "true"
    )
