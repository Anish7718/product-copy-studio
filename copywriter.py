"""
copywriter.py
ShopNest Product Copy Studio - Ollama Edition.
"""

import csv
import json
import os
import re
from pathlib import Path

from dotenv import load_dotenv
from openai import (
    APIConnectionError,
    AuthenticationError,
    BadRequestError,
    NotFoundError,
    OpenAI,
    RateLimitError,
)

from schema import ProductListing, check_listing


# 1. Configuration
HERE = Path(__file__).resolve().parent
load_dotenv(HERE / ".env", override=False)


def get_settings() -> dict:
    """Load local Ollama configuration."""
    provider = os.getenv("LLM_PROVIDER", "ollama").strip().lower()
    if provider != "ollama":
        raise ValueError("This version currently supports Ollama only.")

    endpoint = os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1").strip()
    deployment = os.getenv("OLLAMA_MODEL", "qwen2.5:3b-instruct").strip()
    if not endpoint or not deployment:
        raise RuntimeError("OLLAMA_BASE_URL or OLLAMA_MODEL is missing in .env.")

    return {
        "provider": "ollama",
        "endpoint": endpoint,
        "deployment": deployment,
        "api_key": "ollama",
    }


def create_client(settings: dict) -> OpenAI:
    """Create an OpenAI-compatible Ollama client."""
    return OpenAI(
        base_url=settings["endpoint"],
        api_key="ollama",
        timeout=180.0,
        max_retries=0,
    )


# 2. Product data
def load_products() -> list[dict]:
    """Load catalogue products from CSV."""
    with open(HERE / "data" / "products.csv", encoding="utf-8-sig", newline="") as file:
        return list(csv.DictReader(file))


def product_facts(product: dict) -> str:
    """Labelled product facts. Price is intentionally excluded."""
    features = [f.strip() for f in product["features"].split(";") if f.strip()]
    return (
        f"Product name: {product['name']}\n"
        f"Store category: {product.get('category', '').strip()}\n"
        f"Material: {product['material']}\n"
        f"Size: {product['dimensions']}\n"
        f"Key features: {'; '.join(features)}\n"
        f"Target audience: {product['audience']}"
    )


# 3. Brand voice and examples
BRAND_VOICE = (HERE / "prompts" / "brand_voice.md").read_text(encoding="utf-8-sig")
EXAMPLES = json.loads(
    (HERE / "prompts" / "examples.json").read_text(encoding="utf-8-sig")
)

ALLOWED_CATEGORIES = ["Cookware", "Storage", "Tableware", "Home decor", "Cleaning"]


def few_shot_messages() -> list[dict]:
    """Build few-shot conversation examples."""
    messages = []
    for example in EXAMPLES:
        messages.append({"role": "user", "content": example["facts"]})
        messages.append({
            "role": "assistant",
            "content": json.dumps(example["listing"], ensure_ascii=False),
        })
    return messages


# 4. Prompt Lab
LEVELS = {
    1: "Basic: one-line request",
    2: "Engineered: role + rules",
    3: "Engineered + few-shot examples",
}


def write_copy(client: OpenAI, deployment: str, product: dict, level: int) -> tuple[str, int]:
    """Generate free-text product copy at three prompt levels."""
    if level not in LEVELS:
        raise ValueError("Prompt level must be 1, 2 or 3.")

    if level == 1:
        messages = [{
            "role": "user",
            "content": f"Write a product description for {product['name']}.",
        }]
    else:
        messages = [{"role": "system", "content": BRAND_VOICE}]
        if level == 3:
            messages += few_shot_messages()
        messages.append({"role": "user", "content": product_facts(product)})

    response = client.chat.completions.create(
        model=deployment, messages=messages, temperature=0.7, max_tokens=500,
    )
    content = response.choices[0].message.content or ""
    tokens = response.usage.total_tokens if response.usage else 0
    return content.strip(), tokens


# 5. Price protection
PRICE_PATTERN = re.compile(
    r"₹|\bRs\b\.?|\bRs\.?(?=\d)|\bINR\b|\brupees?\b|\bpric(?:e|es|ed|ing)\b|"
    r"\bcosts?\b|\bdiscount\w*|\boffers?\b|\bdeals?\b|\bsale\b|\bcheap\w*|"
    r"\baffordable\b|\bbudget\b|\bvalue for money\b",
    re.IGNORECASE,
)


def find_price_terms(data: dict, product: dict) -> list[str]:
    """Return price-related words found anywhere in the listing."""
    values = [v for k, v in data.items() if k != "category"]
    text = json.dumps(values, ensure_ascii=False)
    found = [m.group(0) for m in PRICE_PATTERN.finditer(text)]

    price = re.sub(r"\.0+$", "", str(product.get("price_inr", "")).strip())
    if price:
        number = rf"(?<!\d){re.escape(price)}(?!\d)"
        if re.search(number, text) and not re.search(number, product_facts(product)):
            found.append(price)

    return sorted(set(found))


def remove_price_text(value):
    """Last resort: drop sentences or list items that mention price."""
    if isinstance(value, str):
        value = re.sub(r"\boffers\b", "gives", value, flags=re.IGNORECASE)
        value = re.sub(r"\bRs\.\s*", "Rs ", value)
        sentences = re.split(r"(?<=[.!?])\s+", value)
        return " ".join(s for s in sentences if not PRICE_PATTERN.search(s))
    if isinstance(value, list):
        cleaned = [remove_price_text(item) for item in value]
        return [item for item in cleaned if item]
    return value


# 6. Structured listing generation
def build_listing_instructions(product: dict) -> str:
    """Build strict listing-generation instructions."""
    category = product.get("category", "").strip()
    if category not in ALLOWED_CATEGORIES:
        raise ValueError(f"Invalid source category: {category}")

    schema = json.dumps(ProductListing.model_json_schema(), ensure_ascii=False)

    return f"""
You are ShopNest's professional e-commerce copywriter.
Generate one accurate product listing using ONLY the supplied product facts.

STRICT CATEGORY RULE:
You MUST return this exact category: {category}

STRICT PRICE RULES:
- Never mention the product price.
- Never use these: price, cost, offer, deal, discount, sale, budget,
  affordable, value for money, ₹, INR, Rs.
- Product dimensions and quantities are allowed.

FACTUAL ACCURACY:
- Do not invent materials, certifications, benefits or warranties.
- Use simple, natural Indian English.

BRAND VOICE:
{BRAND_VOICE}

OUTPUT REQUIREMENTS:
- Return only one JSON object matching this JSON schema:
{schema}
- Title at most 70 characters. Meta description at most 155 characters.
- 3 to 5 bullet points. 5 to 8 lowercase SEO keywords.
- Image alt text at most 125 characters.
"""


def extract_json(content: str) -> dict:
    """Extract a JSON object from model output."""
    start = (content or "").find("{")
    end = (content or "").rfind("}")
    if start == -1 or end < start:
        raise ValueError("Model did not return a valid JSON object.")
    return json.loads(content[start:end + 1])


def generate_listing(
    client: OpenAI,
    deployment: str,
    product: dict,
    max_attempts: int = 3,
) -> tuple[ProductListing, int]:
    """
    Generate one validated listing.

    A bad output is sent back to the model with the exact problem.
    The category always comes from the CSV, never from the model.
    """
    messages = [
        {"role": "system", "content": build_listing_instructions(product)},
        *few_shot_messages(),
        {"role": "user", "content": product_facts(product)},
    ]
    category = product["category"].strip()
    total_tokens = 0
    last_error = ""

    for attempt in range(1, max_attempts + 1):
        response = client.chat.completions.create(
            model=deployment,
            messages=messages,
            temperature=0.2 + 0.15 * (attempt - 1),
            max_tokens=900,
            response_format={"type": "json_object"},
        )
        content = response.choices[0].message.content or ""
        total_tokens += response.usage.total_tokens if response.usage else 0

        try:
            data = extract_json(content)
            data["category"] = category

            terms = find_price_terms(data, product)
            if terms:
                if attempt < max_attempts:
                    raise ValueError(f"Remove these price-related words: {', '.join(terms)}")
                data = {
                    k: v if k == "category" else remove_price_text(v)
                    for k, v in data.items()
                }
                if find_price_terms(data, product) or not all(data.values()):
                    raise ValueError("Price text could not be removed safely.")

            listing = ProductListing.model_validate(data)
            issues = check_listing(listing, product)
            if issues and attempt < max_attempts:
                raise ValueError(" ".join(issues))
            return listing, total_tokens

        except ValueError as exc:  # covers JSON and Pydantic errors
            last_error = str(exc)
            messages += [
                {"role": "assistant", "content": content},
                {
                    "role": "user",
                    "content": f"Fix this problem and return the full JSON again:\n{last_error}",
                },
            ]

    raise ValueError(
        f"Invalid listing after {max_attempts} attempts: {last_error}"
    )


# 7. Friendly errors
def friendly_error(exc: Exception) -> str:
    """Convert technical errors into understandable messages."""
    if isinstance(exc, AuthenticationError):
        return "Authentication failed. Check the local model configuration."
    if isinstance(exc, NotFoundError):
        return "Model not found. Check the OLLAMA_MODEL setting."
    if isinstance(exc, RateLimitError):
        return "Model request was rate limited. Please wait and retry."
    if isinstance(exc, APIConnectionError):
        return "Could not connect to Ollama. Check whether it is running on port 11434."
    if isinstance(exc, BadRequestError):
        return f"Request rejected by Ollama: {exc}"
    if isinstance(exc, ValueError):
        return str(exc)
    return f"Unexpected error: {exc}"
