import py_compile
import shutil
from pathlib import Path


def read(name):
    return Path(name).read_text(encoding="utf-8-sig")


def swap(text, old, new, name):
    if new in text:
        return text
    if text.count(old) != 1:
        raise SystemExit(f"STOP: expected code not found in {name}. Nothing changed.")
    return text.replace(old, new)


schema = read("schema.py")
code = read("copywriter.py")

schema = swap(
    schema,
    """if (price and re.search(rf"(?<!\\d){price}(?!\\d)", all_text)) or "\u20b9" in all_text or "rs." in all_text:""",
    """plain = re.sub(r"(?<=\\d),(?=\\d)", "", all_text)
    money = r"\u20b9|(?<![a-z])(?:rs\\.?|inr)\\s*\\d|\\brupees?\\b"
    if (price and re.search(rf"(?<!\\d){price}(?!\\d)", plain)) or re.search(money, plain):""",
    "schema.py",
)

code = swap(code, 'product.get("price", "")', 'product.get("price_inr", "")', "copywriter.py")
code = swap(
    code,
    "from schema import ProductListing\n",
    "from schema import ProductListing, check_listing\n",
    "copywriter.py",
)
code = swap(
    code,
    "            return ProductListing.model_validate(data), total_tokens\n",
    """            listing = ProductListing.model_validate(data)
            issues = check_listing(listing, product)
            if issues and attempt < max_attempts:
                raise ValueError(" ".join(issues))
            return listing, total_tokens
""",
    "copywriter.py",
)

for name, text in (("schema.py", schema), ("copywriter.py", code)):
    backup = Path(name + ".bak")
    if not backup.exists():
        shutil.copy(name, backup)
    Path(name).write_text(text, encoding="utf-8")
    py_compile.compile(name, doraise=True)

print("FIX APPLIED. Now run: python -m streamlit run app.py")
