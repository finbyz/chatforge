# Auto-generated LangChain tool for: extract_content_from_url
# Module: Chatbot
from typing import Any
from langchain.tools import tool
import requests
from bs4 import BeautifulSoup

from chatforge.chatbot.doctype.chatbot_settings.chatbot_settings import _get_public_url

@tool("extract_content_from_url", return_direct=False)
def extract_content_from_url_tool(url: str) -> str:
    """
    Extracts all text inside the <main> tag from the given website URL.

    Args:
        url (str): The URL of the website.

    Returns:
        str: Text content inside the <main> tag, or an error message if not found.
    """
    try:
        # public addresses only, checked on every redirect: the URL can come from a chat or a web page
        response = _get_public_url(url, timeout=10)
        response.raise_for_status()
    except (requests.RequestException, ValueError) as e:
        return f"Error fetching URL: {e}"

    soup = BeautifulSoup(response.text, "html.parser")
    main_tag = soup.find("main")
    if main_tag:
        text = main_tag.get_text(separator="\n", strip=True)
        return text
    else:
        body_tag = soup.find("body")
        if body_tag:
            text = body_tag.get_text(separator="\n", strip=True)
            return text
        return "No <main> tag found on this page."
