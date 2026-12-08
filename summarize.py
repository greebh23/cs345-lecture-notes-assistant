
import os
import re

from dotenv import load_dotenv

# --------------------------------------------------
# 1. LOAD ENVIRONMENT CONFIGURATION
# --------------------------------------------------

load_dotenv()

# Get credentials from Azure Key Vault
from keyvault_config import load_keyvault_secrets
load_keyvault_secrets()

# --------------------------------------------------
# 2. AZURE AI LANGUAGE IMPORTS
# --------------------------------------------------

from azure.core.credentials import AzureKeyCredential
from azure.ai.language.conversations import ConversationAnalysisClient

# --------------------------------------------------
# 3. AZURE LANGUAGE CONFIGURATION
# --------------------------------------------------




# --------------------------------------------------
# 4. EXTRACT ACTION ITEMS
# --------------------------------------------------

def extract_action_items_from_text(transcript):
    """
    Extract potential assignments and follow-up tasks
    from the lecture transcript using Python.
    """

    if not isinstance(transcript, str) or not transcript.strip():
        raise ValueError("Transcript cannot be empty.")

    sentences = re.split(
        r'(?<=[.!?])\s+',
        transcript.strip()
    )

    action_keywords = [
        "must",
        "should",
        "need to",
        "needs to",
        "have to",
        "has to",
        "complete",
        "submit",
        "assignment",
        "deadline",
        "due",
        "remember to",
        "make sure",
        "prepare",
        "review",
        "read",
        "write",
	"quiz",
	"meeting",
        "finish"
    ]

    action_items = []

    for sentence in sentences:

        sentence = sentence.strip()

        if not sentence:
            continue

        sentence_lower = sentence.lower()

        if any(
            keyword in sentence_lower
            for keyword in action_keywords
        ):

            if sentence not in action_items:
                action_items.append(sentence)

    return action_items


# --------------------------------------------------
# 5. LECTURE CONVERSATION ANALYSIS
# --------------------------------------------------

def analyze_lecture(transcript):
    """
    Generates a lecture recap using Azure AI Language
    and extracts follow-up tasks using Python.
    """

    if not isinstance(transcript, str) or not transcript.strip():
        raise ValueError("Transcript cannot be empty.")

    LANGUAGE_KEY = os.getenv("AZURE_LANGUAGE_KEY")
    LANGUAGE_ENDPOINT = os.getenv("AZURE_LANGUAGE_ENDPOINT")

    if not LANGUAGE_KEY or not LANGUAGE_ENDPOINT:
        raise ValueError(
            "Azure Language credentials are missing. "
            "Check your Azure Key Vault and environment configuration."
        )

    client = ConversationAnalysisClient(
        endpoint=LANGUAGE_ENDPOINT,
        credential=AzureKeyCredential(LANGUAGE_KEY)
    )

    conversation = {
        "id": "lecture-1",
        "language": "en",
        "modality": "text",
        "conversationItems": [
            {
                "id": "1",
                "text": transcript,
                "role": "Speaker",
                "participantId": "Professor"
            }
        ]
    }

    # Azure supports recap, issue, resolution,
    # chapterTitle and narrative.
    task = {
        "displayName": "Lecture Notes Analysis",
        "analysisInput": {
            "conversations": [conversation]
        },
        "tasks": [
            {
                "taskName": "Lecture Recap",
                "kind": "ConversationalSummarizationTask",
                "parameters": {
                    "summaryAspects": ["recap"]
                }
            }
        ]
    }

    try:

        # Submit conversation analysis.
        poller = client.begin_conversation_analysis(
            task=task
        )

        # Wait for Azure to finish processing.
        result = poller.result()

        summaries = {}

        task_results = result["tasks"]["items"]

        for task_result in task_results:

            if task_result["status"] != "succeeded":
                raise RuntimeError(
                    f"Task failed: {task_result['taskName']}"
                )

            conversations = (
                task_result["results"]["conversations"]
            )

            if not conversations:
                continue

            for summary in conversations[0].get(
                "summaries", []
            ):

                summaries[summary["aspect"]] = (
                    summary["text"]
                )

        # Extract action items separately.
        action_items = extract_action_items_from_text(
            transcript
        )

        return {
            "summary": summaries.get("recap", ""),
            "action_items": action_items
        }

    finally:
        client.close()


# --------------------------------------------------
# 6. GENERATE LECTURE SUMMARY
# --------------------------------------------------

def generate_summary(transcript):
    """
    Generate a concise lecture summary using Azure AI Language.
    """

    result = analyze_lecture(transcript)

    return result["summary"]


# --------------------------------------------------
# 7. EXTRACT ACTION ITEMS
# --------------------------------------------------

def extract_action_items(transcript):
    """
    Extract assignments and follow-up tasks.
    """

    return extract_action_items_from_text(transcript)
