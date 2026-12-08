
// ==========================================
// 1. GET HTML ELEMENTS
// ==========================================

const startBtn = document.getElementById("startBtn");
const stopBtn = document.getElementById("stopBtn");
const submitBtn = document.getElementById("submitBtn");

const audioFile = document.getElementById("audioFile");
const audioPreview = document.getElementById("preview");

const statusMessage = document.getElementById("status");
const results = document.getElementById("results");


// ==========================================
// 2. RECORDING VARIABLES
// ==========================================

let mediaRecorder = null;
let audioChunks = [];
let recordedAudio = null;


// ==========================================
// 3. DISPLAY STATUS MESSAGES
// ==========================================

function showStatus(message, type = "") {

    statusMessage.textContent = message;

    statusMessage.className = "status";

    if (type === "error") {

        statusMessage.classList.add("error");

    } else if (type === "success") {

        statusMessage.classList.add("success");

    }

}


// ==========================================
// 4. START AUDIO RECORDING
// ==========================================

startBtn.addEventListener("click", async () => {

    try {

        if (!navigator.mediaDevices ||
            !navigator.mediaDevices.getUserMedia) {

            throw new Error(
                "Microphone recording requires HTTPS or localhost."
            );

        }

        const stream = await navigator.mediaDevices.getUserMedia({
            audio: true
        });

        audioChunks = [];

        let options = {};

        // Select a supported recording format

        if (MediaRecorder.isTypeSupported("audio/webm;codecs=opus")) {

            options.mimeType = "audio/webm;codecs=opus";

        } else if (MediaRecorder.isTypeSupported("audio/ogg;codecs=opus")) {

            options.mimeType = "audio/ogg;codecs=opus";

        }

        mediaRecorder = new MediaRecorder(stream, options);

        mediaRecorder.ondataavailable = (event) => {

            if (event.data.size > 0) {

                audioChunks.push(event.data);

            }

        };

        mediaRecorder.onstop = () => {

            const mimeType =
                mediaRecorder.mimeType || "audio/webm";

            recordedAudio = new Blob(audioChunks, {
                type: mimeType
            });

            const audioURL = URL.createObjectURL(recordedAudio);

            audioPreview.src = audioURL;

            audioPreview.classList.remove("hidden");

            stream.getTracks().forEach(track => track.stop());

            showStatus(
                "Recording completed. Ready to submit.",
                "success"
            );

            document.getElementById("recordStatus").textContent =
                "Recording completed.";

        };

        mediaRecorder.start();

        recordedAudio = null;

        audioFile.value = "";

        startBtn.disabled = true;
        stopBtn.disabled = false;

        showStatus("Recording in progress...");

        document.getElementById("recordStatus").textContent =
            "Recording in progress...";

    }

    catch (error) {

        showStatus(
            "Microphone access failed: " + error.message,
            "error"
        );

    }

});


// ==========================================
// 5. STOP AUDIO RECORDING
// ==========================================

stopBtn.addEventListener("click", () => {

    if (mediaRecorder && mediaRecorder.state === "recording") {

        mediaRecorder.stop();

        startBtn.disabled = false;
        stopBtn.disabled = true;

    }

});


// ==========================================
// 6. HANDLE AUDIO FILE SELECTION
// ==========================================

audioFile.addEventListener("change", () => {

    if (audioFile.files.length > 0) {

        recordedAudio = null;

        audioPreview.pause();
        audioPreview.removeAttribute("src");
        audioPreview.classList.add("hidden");

        showStatus(
            "Audio file selected: " + audioFile.files[0].name,
            "success"
        );

    }

});


// ==========================================
// 7. DISPLAY KEY PHRASES
// ==========================================

function displayKeyPhrases(phrases) {

    const container = document.getElementById("keyPhrases");

    container.replaceChildren();

    if (!phrases || phrases.length === 0) {

        container.textContent = "No key phrases detected.";

        return;

    }

    phrases.forEach(phrase => {

        const tag = document.createElement("span");

        tag.className = "tag";

        tag.textContent = phrase;

        container.appendChild(tag);

    });

}


// ==========================================
// 8. DISPLAY NAMED ENTITIES
// ==========================================

function displayEntities(entities) {

    const tableBody = document.getElementById("entities");

    tableBody.replaceChildren();

    if (!entities || entities.length === 0) {

        const row = document.createElement("tr");

        const cell = document.createElement("td");

        cell.colSpan = 3;

        cell.textContent = "No named entities detected.";

        row.appendChild(cell);

        tableBody.appendChild(row);

        return;

    }

    entities.forEach(entity => {

        const row = document.createElement("tr");

        const values = [

            entity.text || "N/A",

            entity.category || "N/A",

            entity.confidence != null
                ? Number(entity.confidence).toFixed(2)
                : "N/A"

        ];

        values.forEach(value => {

            const cell = document.createElement("td");

            cell.textContent = value;

            row.appendChild(cell);

        });

        tableBody.appendChild(row);

    });

}


// ==========================================
// 9. DISPLAY SENTIMENT ANALYSIS
// ==========================================

function displaySentiment(sentiment) {

    const label = document.getElementById("sentiment");

    const scores = document.getElementById("sentimentScores");

    label.textContent =
        "Overall sentiment: " +
        (sentiment?.label || "Unknown");

    const confidence = sentiment?.confidence_scores || {};

    scores.textContent =

        "Positive: " +
        (confidence.positive ?? "N/A") +

        " | Neutral: " +
        (confidence.neutral ?? "N/A") +

        " | Negative: " +
        (confidence.negative ?? "N/A");

}


// ==========================================
// 10. DISPLAY STUDY MATERIALS
// ==========================================

function displayStudyMaterials(materials) {

    const summary =
        document.getElementById("lectureSummary");

    const notes =
        document.getElementById("notes");

    const glossary =
        document.getElementById("glossary");

    const quiz =
        document.getElementById("quiz");


    // Lecture summary

    summary.textContent =
        materials?.lecture_summary ||
        "No lecture summary available.";


    // Structured notes

    notes.replaceChildren();

    const structuredNotes =
        materials?.structured_notes || [];

    structuredNotes.forEach(note => {

        const heading = document.createElement("h3");

        heading.textContent = note.topic || "Untitled topic";

        notes.appendChild(heading);

        (note.details || []).forEach(detail => {

            const paragraph = document.createElement("p");

            paragraph.textContent = detail;

            notes.appendChild(paragraph);

        });

    });

    if (structuredNotes.length === 0) {

        notes.textContent = "No structured notes available.";

    }


    // Glossary

    glossary.replaceChildren();

    const glossaryItems = materials?.glossary || [];

    glossaryItems.forEach(item => {

        const paragraph = document.createElement("p");

        paragraph.textContent =

            (item.term || "Unknown term") +
            ": " +
            (item.context || "No context available");

        glossary.appendChild(paragraph);

    });

    if (glossaryItems.length === 0) {

        glossary.textContent = "No glossary terms available.";

    }


    // Quiz questions

    quiz.replaceChildren();

    const questions = materials?.quiz_questions || [];

    questions.forEach((item, index) => {

        const question = document.createElement("p");

        question.textContent =

            (index + 1) +
            ". " +
            (item.question || "Question unavailable") +
            " Answer: " +
            (item.answer || "Answer unavailable");

        quiz.appendChild(question);

    });

    if (questions.length === 0) {

        quiz.textContent = "No quiz questions available.";

    }

}


// ==========================================
// 11. DISPLAY AZURE NEURAL TEXT-TO-SPEECH
// ==========================================

function displayTTS(data) {

    const player =
        document.getElementById("ttsPlayer");

    const container =
        document.getElementById("ttsContainer");

    const voiceLabel =
        document.getElementById("ttsVoice");

    const audio = data?.summary_audio;


    // Check whether Azure returned audio

    if (audio && audio.audio_base64) {

        const mimeType =
            audio.mime_type || "audio/mpeg";

        player.src =
            "data:" +
            mimeType +
            ";base64," +
            audio.audio_base64;

        container.classList.remove("hidden");

        voiceLabel.textContent =

            "Voice: " +
            (audio.voice || "Azure Neural Voice") +

            " | Format: " +
            (audio.format || "MP3");

        player.load();

    }

    else {

        player.pause();

        player.removeAttribute("src");

        player.load();

        container.classList.add("hidden");

        voiceLabel.textContent =
            "Audio summary is currently unavailable.";

    }

}


// ==========================================
// 12. DISPLAY PROCESSING METRICS
// ==========================================

function displayMetrics(metrics) {

    document.getElementById("metrics").textContent =

        "Unique key terms: " +

        (metrics?.unique_key_terms ?? 0) +

        " | Audio duration: " +

        (metrics?.audio_duration_minutes ?? 0) +

        " minutes | Key terms per minute: " +

        (metrics?.key_terms_per_minute ?? 0);

}


// ==========================================
// 13. SUBMIT AUDIO TO FLASK
// ==========================================

submitBtn.addEventListener("click", async () => {

    let audioToUpload = null;


    // Prefer recorded audio if available

    if (recordedAudio) {

        let extension = "webm";

        if (recordedAudio.type.includes("ogg")) {

            extension = "ogg";

        } else if (recordedAudio.type.includes("mp4")) {

            extension = "mp4";

        }

        audioToUpload = new File(

            [recordedAudio],

            "recording." + extension,

            {
                type: recordedAudio.type
            }

        );

    }


    // Otherwise use uploaded audio

    else if (audioFile.files.length > 0) {

        audioToUpload = audioFile.files[0];

    }


    // Validate audio selection

    if (!audioToUpload) {

        showStatus(
            "Please record or upload an audio file.",
            "error"
        );

        return;

    }


    // Prepare audio for Flask

    const formData = new FormData();

    formData.append("audio", audioToUpload);


    // Disable submit button during processing

    submitBtn.disabled = true;

    results.classList.add("hidden");

    showStatus(
        "Processing audio. Please wait..."
    );


    try {

        // Send audio to Flask backend

        const response = await fetch("/process", {

            method: "POST",

            body: formData

        });


        // Read response

        const data = await response.json();


        // Check for backend errors

        if (!response.ok) {

            throw new Error(
                data.error || "Audio processing failed."
            );

        }


        // ==================================
        // 14. DISPLAY TRANSCRIPTION
        // ==================================

        document.getElementById("transcript").textContent =

            data.transcription?.transcript ||
            "No transcript available.";


        // ==================================
        // 15. DISPLAY LANGUAGE ANALYSIS
        // ==================================

        displayKeyPhrases(

            data.analysis?.key_phrases || []

        );


        displayEntities(

            data.analysis?.entities || []

        );


        displaySentiment(

            data.analysis?.sentiment || {}

        );


        // ==================================
        // 16. DISPLAY ANALYSIS SUMMARY
        // ==================================

        document.getElementById("summary").textContent =

            data.summary ||
            "No analysis summary available.";


        // ==================================
        // 17. DISPLAY STUDY MATERIALS
        // ==================================

        displayStudyMaterials(

            data.study_materials || {}

        );


        // ==================================
        // 18. DISPLAY AZURE TEXT-TO-SPEECH
        // ==================================

        displayTTS(data);


        // ==================================
        // 19. DISPLAY PROCESSING METRICS
        // ==================================

        displayMetrics(

            data.metrics || {}

        );


        // ==================================
        // 20. SHOW RESULTS
        // ==================================

        results.classList.remove("hidden");

        showStatus(
            "Audio successfully processed!",
            "success"
        );

        // Scroll to results

        results.scrollIntoView({
            behavior: "smooth",
            block: "start"
        });

    }


    // ======================================
    // 21. ERROR HANDLING
    // ======================================

    catch (error) {

        console.error("Processing error:", error);

        showStatus(
            "Error: " + error.message,
            "error"
        );

    }


    // ======================================
    // 22. RE-ENABLE SUBMIT BUTTON
    // ======================================

    finally {

        submitBtn.disabled = false;

    }

});
