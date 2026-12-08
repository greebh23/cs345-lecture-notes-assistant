import os


from azure.identity import DefaultAzureCredential
from azure.keyvault.secrets import SecretClient



def load_keyvault_secrets():
    """
    Authenticate to Azure Key Vault and retrieve application secrets.


    Locally: Uses the developer's Azure CLI login.
    On Azure: Uses the App Service Managed Identity.
    """


    vault_url = os.environ.get("AZURE_KEY_VAULT_URL")


    if not vault_url:
        raise ValueError("AZURE_KEY_VAULT_URL is not configured")


    # Automatically selects the appropriate Azure identity.
    credential = DefaultAzureCredential()


    # Connect to Key Vault.
    client = SecretClient(
        vault_url=vault_url,
        credential=credential
    )


    # Map Key Vault secret names to application environment variables.
    secrets = {
        "AZURE_SPEECH_KEY": "AZURE-SPEECH-KEY",
        "AZURE_LANGUAGE_KEY": "AZURE-LANGUAGE-KEY",
        "APPLICATIONINSIGHTS_CONNECTION_STRING":
            "APPLICATIONINSIGHTS-CONNECTION-STRING"
    }


    # Retrieve each secret and load it into the environment.
    for env_name, secret_name in secrets.items():
        secret = client.get_secret(secret_name)


        if not secret.value:
            raise ValueError(
                f"Secret {secret_name} is empty"
            )


        os.environ[env_name] = secret.value


    print("Successfully loaded application secrets from Key Vault.")


    return True
