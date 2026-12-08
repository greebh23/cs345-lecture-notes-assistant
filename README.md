# cs345-lecture-notes-assistant

This Lecture Notes Assistant is a Python Flask application designed to help students review lecture recordings more efficiently. Using Azure AI Speech, the application converts uploaded audio into text transcripts. Azure AI Language then identifies key phrases, entities, and confidence scores. The application also generates structured study notes, a glossary of important terms, and three self-check quiz questions to help students review important concepts and check their understanding of the lecture material. It also tracks the number of unique key terms extracted per minute of audio to measure its performance.

## Architecture Description

The application follows a processing workflow that begins when a user uploads a lecture recording through the Flask application. Azure AI Speech converts the uploaded recording into a text transcript. The transcript is then processed by Azure AI Language to identify important information and generate organized study materials, including a summary, key terms, and review questions. Once the lecture summary has been generated, Azure AI Speech converts it into audio. The application then presents the completed notes and audio summary to the user.

### Azure Services

Azure AI Speech is responsible for converting lecture recordings into text and generating audio summaries. Azure AI Language analyzes the transcripts and helps generate lecture notes and study materials. Azure Key Vault securely stores API keys and application configuration secrets. Azure Application Insights collects application telemetry, errors, and performance information. Azure App Service hosts the Flask application and makes it accessible through the web.

## Prerequisites

Before running the application, make sure Python 3.10 or later, Git, and the Azure CLI are installed. You will also need an Azure subscription, access to the required Azure AI services, an Azure Key Vault, and an Azure Application Insights resource.

## Setup Instructions

### 1. Clone the Repository

First, clone the project repository and navigate into the project folder.

```bash
git clone https://github.com/greebh23/cs345-lecture-notes-assistant.git
cd <repository-folder>
```

### 2. Install Dependencies

After activating the virtual environment, install the Python packages required by the application using the project's requirements file.

```bash
pip install -r requirements.txt
```

The project uses Azure libraries such as `azure-identity` and `azure-keyvault-secrets` to authenticate with Azure and retrieve secrets from Key Vault.

### 3. Sign in to Azure

Use the Azure CLI to sign in to your Azure account.

```bash
az login
```

After signing in, select the Azure subscription that contains your project resources.

```bash
az account set --subscription "<subscription-id>"
```

### 4. Configure Azure Key Vault

The application retrieves its service credentials from Azure Key Vault through the `keyvault_config.py` module. To configure Key Vault, first create a resource group and a Key Vault if they do not already exist.

```bash
az group create --name <resource-group> --location <location>

az keyvault create \
  --name <key-vault-name> \
  --resource-group <resource-group> \
  --location <location> \
  --enable-rbac-authorization true
```

For local development, authenticate through the Azure CLI and grant your Azure account permission to read secrets from the Key Vault.

```bash
az role assignment create \
  --role "Key Vault Secrets User" \
  --assignee "<your-user-object-id>" \
  --scope "<key-vault-resource-id>"
```

Next, add the required secrets to Key Vault. Use the exact secret names expected by `keyvault_config.py` for the Azure Speech API key, Azure Language API key, and Application Insights connection string.

```bash
az keyvault secret set \
  --vault-name <key-vault-name> \
  --name <speech-secret-name> \
  --value "<speech-api-key>"

az keyvault secret set \
  --vault-name <key-vault-name> \
  --name <language-secret-name> \
  --value "<language-api-key>"

az keyvault secret set \
  --vault-name <key-vault-name> \
  --name <application-insights-secret-name> \
  --value "<application-insights-connection-string>"
```

The application also needs the Key Vault URL to locate the vault. Set this value in your local environment. On Windows PowerShell, use:

```powershell
$env:AZURE_KEY_VAULT_URL = "https://<key-vault-name>.vault.azure.net/"
```

On macOS or Linux, use:

```bash
export AZURE_KEY_VAULT_URL="https://<key-vault-name>.vault.azure.net/"
```

### 5. Configure Azure App Service Managed Identity

When deploying the application to Azure App Service, enable its system-assigned managed identity. This allows the application to authenticate with Key Vault without storing separate credentials for accessing it.

```bash
az webapp identity assign \
  --name <app-service-name> \
  --resource-group <resource-group>
```

After enabling the identity, retrieve its principal ID.

```bash
az webapp identity show \
  --name <app-service-name> \
  --resource-group <resource-group> \
  --query principalId \
  --output tsv
```

Grant the managed identity permission to retrieve secrets from Key Vault.

```bash
az role assignment create \
  --role "Key Vault Secrets User" \
  --assignee "<managed-identity-principal-id>" \
  --scope "<key-vault-resource-id>"
```

Finally, configure the Key Vault URL as an application setting in Azure App Service.

```bash
az webapp config appsettings set \
  --name <app-service-name> \
  --resource-group <resource-group> \
  --settings AZURE_KEY_VAULT_URL="https://<key-vault-name>.vault.azure.net/"
```

### 6. Run the Application Locally

Once the required Azure resources, environment settings, and permissions have been configured, start the Flask application using:

```bash
python app.py
```

Open the local address displayed in the terminal to access the Lecture Notes Analyzer.

## Provisioning and Infrastructure Commands

The Azure CLI commands provided in the setup instructions are used to create the resource group and Key Vault, configure access permissions, and enable the App Service managed identity. The Azure AI Speech, Azure AI Language, Application Insights, and App Service resources must also exist and be configured for the application to run. If these resources have not already been created, they must be provisioned through the Azure portal.

## Part I Extensions

### 1. Summary and Action Items

This extension allows users to generate a concise summary of their lecture recording and identify the main action items or important tasks discussed in the lecture. It helps students quickly review the key information and keep track of important points without having to listen to the entire recording again.

### 2. Azure Key Vault Integration

This extension uses Azure Key Vault to securely store and retrieve sensitive application credentials, including API keys and the Application Insights connection string. The application uses DefaultAzureCredential() to access Key Vault, allowing it to use Azure CLI authentication locally and Managed Identity when deployed to Azure App Service. This keeps sensitive credentials out of the source code and improves application security.

## Conclusion

The Lecture Notes Analyzer combines Azure AI services with cloud hosting, secure secrets management, and application monitoring. Its architecture separates the main processing stages, making the application easier to maintain and allowing individual services to be updated as project requirements change.
