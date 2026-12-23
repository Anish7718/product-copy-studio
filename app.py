"""
app.py - ShopNest Product Copy Studio (Streamlit UI only).

Run with: streamlit run app.py
Tab 1 compares prompt levels.
Tab 2 generates one structured listing.
Tab 3 generates listings for every product and offers a JSON download.
"""

import json

import streamlit as st

from copywriter import (
    LEVELS,
    create_client,
    friendly_error,
    generate_listing,
    get_settings,
    load_products,
    write_copy,
)
from schema import check_listing

st.set_page_config(page_title="ShopNest Product Copy Studio", page_icon="🛒", layout="wide")
st.title("🛒 ShopNest Product Copy Studio")
st.caption("Turn product facts into consistent, on-brand listings your store can save.")


@st.cache_resource
def load_client():
    settings = get_settings()
    return create_client(settings), settings["deployment"]


try:
    client, deployment = load_client()
    products = load_products()
except Exception as exc:
    st.error(str(exc))
    st.stop()

names = [p["name"] for p in products]
tab_lab, tab_one, tab_batch = st.tabs(["🧪 Prompt Lab", "📦 Structured listing", "📚 Batch export"])

# ---------------------------------------------------------------------------
# Tab 1: same product, three prompt levels, side by side
# ---------------------------------------------------------------------------
with tab_lab:
    st.subheader("How much does the prompt matter?")
    choice = st.selectbox("Product", names, key="lab_product")
    product = products[names.index(choice)]
    with st.expander("Product facts from the CSV"):
        st.json(product)

    if st.button("Write copy at all 3 levels", type="primary"):
        columns = st.columns(3)
        for level, column in zip(LEVELS, columns):
            with column:
                st.markdown(f"**Level {level}: {LEVELS[level]}**")
                try:
                    with st.spinner("Writing..."):
                        text, tokens = write_copy(client, deployment, product, level)
                    st.write(text)
                    st.caption(f"{tokens} tokens · {len(text.split())} words")
                except Exception as exc:
                    st.error(friendly_error(exc))
        st.info("Run it twice. Which level gives copy you could publish without editing, every time?")

# ---------------------------------------------------------------------------
# Tab 2: one product -> one validated ProductListing
# ---------------------------------------------------------------------------
with tab_one:
    st.subheader("Structured listing (always valid JSON)")
    choice = st.selectbox("Product", names, key="one_product")
    product = products[names.index(choice)]

    if st.button("Generate listing", type="primary"):
        try:
            with st.spinner("Generating..."):
                listing, tokens = generate_listing(client, deployment, product)
        except Exception as exc:
            st.error(friendly_error(exc))
            st.stop()

        issues = check_listing(listing, product)
        if issues:
            st.warning("Needs a human check:\n- " + "\n- ".join(issues))
        else:
            st.success(f"Passes all ShopNest rules · {tokens} tokens")

        left, right = st.columns(2)
        with left:
            st.markdown("**How it looks on the store**")
            st.markdown(f"### {listing.title}")
            st.caption(f"Category: {listing.category}")
            st.write(listing.short_description)
            st.markdown("\n".join(f"- {b}" for b in listing.bullet_points))
        with right:
            st.markdown("**What the database receives**")
            st.json(listing.model_dump())

# ---------------------------------------------------------------------------
# Tab 3: every product -> one JSON file
# ---------------------------------------------------------------------------
with tab_batch:
    st.subheader("Generate listings for the whole catalogue")
    st.write(f"{len(products)} products in `data/products.csv`. Each one is a separate model call.")

    if st.button("Generate all", type="primary"):
        results, total_tokens = [], 0
        progress = st.progress(0.0)
        for i, product in enumerate(products, start=1):
            try:
                listing, tokens = generate_listing(client, deployment, product)
                total_tokens += tokens
                results.append({
                    "sku": product["sku"],
                    "listing": listing.model_dump(),
                    "issues": check_listing(listing, product)
                })
            except Exception as exc:
                results.append({"sku": product["sku"], "error": friendly_error(exc)})

            progress.progress(i / len(products), text=f"{i}/{len(products)}: {product['name']}")

        ready = sum(1 for r in results if not r.get("issues") and "error" not in r)
        st.success(f"Done · {ready}/{len(results)} ready to publish · {total_tokens} tokens in total")

        st.dataframe([
            {
                "sku": r["sku"],
                "title": r.get("listing", {}).get("title", "-"),
                "status": r.get("error") or (
                    "✅ ready" if not r["issues"] else "⚠️ " + "; ".join(r["issues"])
                )
            }
            for r in results
        ], width="stretch")

        st.download_button(
            "⬇️ Download listings.json",
            data=json.dumps(results, indent=2, ensure_ascii=False),
            file_name="listings.json",
            mime="application/json"
        )
