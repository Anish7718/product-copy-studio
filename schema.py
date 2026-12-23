"""
schema.py - the exact shape of a ShopNest product listing, plus the shop's rules.

Two different kinds of checks live here:
  1. The SCHEMA (ProductListing) - sent to the model. Structured outputs
     guarantee the reply has exactly these fields and types.
  2. The BUSINESS RULES (check_listing) - run by our code afterwards. A schema
     can guarantee "title is a string" but not "title is under 70 characters
     and contains no banned words". That is our job.
"""

import re
from typing import Literal

from pydantic import BaseModel, Field

# The only categories ShopNest's website accepts. Using Literal turns this into
# an "enum" in the JSON schema, so the model cannot invent a new category.
Category = Literal["Cookware", "Storage", "Tableware", "Home decor", "Cleaning"]


class ProductListing(BaseModel):
    """One product listing, ready to save in the shop's database."""

    title: str = Field(description="Product title, at most 70 characters: product type + key feature + size or variant. No brand name, no price.")
    category: Category = Field(description="The single best-matching store category.")
    short_description: str = Field(description="2 to 3 sentences (40-60 words) on who it is for and the main benefit.")
    bullet_points: list[str] = Field(description="3 to 5 benefit-led bullet points, each under 20 words, each starting with a capital letter.")
    seo_keywords: list[str] = Field(description="5 to 8 lowercase search phrases an Indian shopper would type.")
    meta_description: str = Field(description="Search-engine snippet, at most 155 characters.")
    image_alt_text: str = Field(description="Alt text describing the product photo for screen-reader users, under 125 characters.")


# ---------------------------------------------------------------------------
# ShopNest's brand rules, checked in code after the model replies
# ---------------------------------------------------------------------------
BANNED_WORDS = ["best", "guaranteed", "100%", "miracle", "cheapest", "no.1", "world-class"]


def check_listing(listing: ProductListing, product: dict) -> list[str]:
    """Return a list of rule violations. An empty list means 'ready to publish'."""
    issues = []
    if len(listing.title) > 70:
        issues.append(f"Title is {len(listing.title)} characters (max 70).")
    if len(listing.meta_description) > 155:
        issues.append(f"Meta description is {len(listing.meta_description)} characters (max 155).")
    if not 3 <= len(listing.bullet_points) <= 5:
        issues.append(f"{len(listing.bullet_points)} bullet points (need 3-5).")
    if not 5 <= len(listing.seo_keywords) <= 8:
        issues.append(f"{len(listing.seo_keywords)} SEO keywords (need 5-8).")
    if len(listing.image_alt_text) > 125:
        issues.append("Alt text is longer than 125 characters.")

    all_text = " ".join([listing.title, listing.short_description, listing.meta_description,
                         *listing.bullet_points]).lower()
    for word in BANNED_WORDS:
        # (?<!\w) and (?!\w) = "not part of a longer word", so "best," matches but "bestseller" doesn't
        if re.search(rf"(?<!\w){re.escape(word)}(?!\w)", all_text):
            issues.append(f'Uses the banned claim "{word}".')
    price = str(product.get("price_inr", "")).strip()
    plain = re.sub(r"(?<=\d),(?=\d)", "", all_text)
    money = r"₹|(?<![a-z])(?:rs\.?|inr)\s*\d|\brupees?\b"
    if (price and re.search(rf"(?<!\d){price}(?!\d)", plain)) or re.search(money, plain):
        issues.append("Mentions the price (prices change; keep them out of copy).")
    return issues
