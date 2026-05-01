import os
from dotenv import load_dotenv

load_dotenv()

# === LLM + storage ===
OPENAI_API_KEY = os.getenv("OPENAI_API_KEY", "")
ELASTICSEARCH_URL = os.getenv("ELASTICSEARCH_URL", "http://127.0.0.1:9200")

# === Local single-tenant identity ===
# After dropping the auth layer this app is single-user / local-only. Every
# write that used to be scoped by `current_user.uuid` is now stamped with
# this constant so existing data (created under the legacy frida16571 account)
# stays addressable. Override via .env if you ever clone the project for
# someone else without redoing the auth layer.
LOCAL_OWNER_UUID = os.getenv(
    "LOCAL_OWNER_UUID",
    "b7722e66-9c42-49df-974f-94e08b81a23f",
)
LOCAL_USERNAME = os.getenv("LOCAL_USERNAME", "frida16571")
LOCAL_EMAIL = os.getenv("LOCAL_EMAIL", "frida16571@gmail.com")
