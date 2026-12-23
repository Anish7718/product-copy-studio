import csv
import json
import os
import re
from pathlib import Path

import streamlit as st
from dotenv import load_dotenv
from openai import (
    APIConnectionError,
    AuthenticationError,
    BadRequestError,
    NotFoundError,
    OpenAI,
    RateLimitError,
)
from schema import ProductListing

load_dotenv()

HERE = Path(__file__).parent

def config_value(name, default=""):
    value = os.getenv(name, "")

    if not value:
        try:
            value = st.secrets.get(name, default)
        except Exception:
            value = default

    return str(value).strip()


def get_settings():

    provider = config_value("LLM_PROVIDER", "ollama").lower()

    if provider == "groq":
        api_key = config_value("GROQ_API_KEY")
        model = config_value("GROQ_MODEL")

        if not api_key:
            raise RuntimeError("Missing GROQ_API_KEY in Streamlit Secrets.")

        if not model:
            raise RuntimeError("Missing GROQ_MODEL in Streamlit Secrets.")

        return {
            "provider": "groq",
            "api_key": api_key,
            "endpoint": "https://api.groq.com/openai/v1",
            "deployment": model,
        }

    if provider == "ollama":
        return {
            "provider": "ollama",
            "api_key": "ollama",
            "endpoint": config_value(
                "OLLAMA_BASE_URL",
                "http://127.0.0.1:11434/v1"
            ),
            "deployment": config_value(
                "OLLAMA_MODEL",
                "qwen2.5:3b-instruct"
            ),
        }

    if provider == "azure":
        endpoint = config_value("AZURE_OPENAI_ENDPOINT")
        api_key = config_value("AZURE_OPENAI_API_KEY")
        deployment = config_value("AZURE_OPENAI_DEPLOYMENT")

        if not all([endpoint, api_key, deployment]):
            raise RuntimeError("Azure configuration is incomplete.")

        return {
            "provider": "azure",
            "api_key": api_key,
            "endpoint": endpoint.rstrip("/") + "/openai/v1",
            "deployment": deployment,
        }

    raise RuntimeError(f"Unsupported LLM provider: {provider}")


def create_client(settings):

    return OpenAI(
        base_url=settings["endpoint"],
        api_key=settings["api_key"],
        timeout=180.0,
    )


def load_products():

    with open(
        HERE / "data" / "products.csv",
        encoding="utf-8-sig",
        newline=""
    ) as f:
        return list(csv.DictReader(f))


def product_facts(product):

    features = "; ".join(
        x.strip() for x in product["features"].split(";")
    )

    return (
        f"Product name: {product['name']}\n"
        f"Category: {product['category']}\n"
        f"Material: {product['material']}\n"
        f"Size: {product['dimensions']}\n"
        f"Key features: {features}\n"
        f"Made for: {product['audience']}"
    )


BRAND_VOICE = (
    HERE / "prompts" / "brand_voice.md"
).read_text(encoding="utf-8-sig")

EXAMPLES = json.loads(
    (HERE / "prompts" / "examples.json").read_text(encoding="utf-8-sig")
)


def few_shot_messages():

    messages = []

    for ex in EXAMPLES:
        messages.append({
            "role": "user",
            "content": ex["facts"]
        })

        messages.append({
            "role": "assistant",
            "content": json.dumps(
                ex["listing"],
                ensure_ascii=False
            )
        })

    return messages


LEVELS = {
    1: "Basic: one-line request",
    2: "Engineered: role + rules",
    3: "Engineered + few-shot examples",
}


def _chat(client, deployment, messages, max_tokens=800, json_mode=False):

    kwargs = {
        "model": deployment,
        "messages": messages,
        "temperature": 0.2 if json_mode else 0.7,
        "max_tokens": max_tokens,
    }

    if json_mode:
        kwargs["response_format"] = {"type": "json_object"}

    return client.chat.completions.create(**kwargs)


def write_copy(client, deployment, product, level):

    if level == 1:
        messages = [{
            "role": "user",
            "content": f"Write a product description for {product['name']}."
        }]

    elif level == 2:
        messages = [
            {"role": "system", "content": BRAND_VOICE},
            {"role": "user", "content": product_facts(product)}
        ]

    else:
        messages = [
            {"role": "system", "content": BRAND_VOICE}
        ] + few_shot_messages() + [
            {"role": "user", "content": product_facts(product)}
        ]

    response = _chat(
        client,
        deployment,
        messages,
        max_tokens=500
    )

    return (
        response.choices[0].message.content or "",
        response.usage.total_tokens
    )


def generate_listing(client, deployment, product):

    instructions = (
        BRAND_VOICE
        + "\nReturn one JSON object matching the required ProductListing schema. "
        + "\nThe category MUST be exactly: "
        + product["category"]
        + "\nNever mention the product price."
        + "\nDo not invent product features."
    )

    messages = [
        {"role": "system", "content": instructions}
    ] + few_shot_messages() + [
        {"role": "user", "content": product_facts(product)}
    ]

    response = _chat(
        client,
        deployment,
        messages,
        max_tokens=1200,
        json_mode=True
    )

    content = response.choices[0].message.content

    if not content:
        raise ValueError("The model returned an empty response.")

    try:
        data = json.loads(content)

    except json.JSONDecodeError:
        match = re.search(r"\{.*\}", content, re.DOTALL)

        if not match:
            raise ValueError("Model did not return valid JSON.")

        data = json.loads(match.group())

    listing = ProductListing.model_validate(data)

    return listing, response.usage.total_tokens


def friendly_error(exc):

    if isinstance(exc, AuthenticationError):
        return "API authentication failed. Check the provider API key."

    if isinstance(exc, NotFoundError):
        return "Model or API endpoint not found. Check the model ID."

    if isinstance(exc, RateLimitError):
        return "Rate limit reached. Wait and retry."

    if isinstance(exc, APIConnectionError):
        return "Could not connect to the LLM provider. Check connectivity."

    if isinstance(exc, BadRequestError):
        return f"Request rejected: {exc}"

    return f"Generation error: {exc}"
