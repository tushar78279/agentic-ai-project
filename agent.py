"""
Core Agent Logic - PC Build & Laptop Advisor
==============================================
This file contains the "brain" of the agentic AI system:
  PLANNER -> RESEARCH (with live prices) -> COMPATIBILITY CHECK -> CRITIC -> (retry loop)

We'll understand each function deeply later - right now, goal is a working end-to-end system.
"""

import requests
import json
import re
import time

# ============ CONFIG - keys live in config.py (NOT committed to GitHub - see config.example.py) ============
from config import GEMINI_API_KEY, SERPAPI_KEY

# gemini-3.1-flash-lite: current stable (GA) lite model, built for high-volume/cost-efficient use - good free tier fit
GEMINI_URL = f"https://generativelanguage.googleapis.com/v1beta/models/gemini-3.1-flash-lite:generateContent?key={GEMINI_API_KEY}"


# ============ BASE LLM CALLS ============

def _extract_retry_delay(error_data, default_seconds=15):
    """Reads Google's own suggested wait time from the 429 error, so we wait exactly as long as needed."""
    try:
        details = error_data.get("error", {}).get("details", [])
        for d in details:
            if d.get("@type", "").endswith("RetryInfo"):
                delay_str = d.get("retryDelay", f"{default_seconds}s")
                return int(re.sub(r"[^\d]", "", delay_str)) + 1
    except Exception:
        pass
    return default_seconds


def ask_gemini(prompt, max_retries=2):
    """Send a prompt to Gemini, get back plain text. Auto-retries once/twice if rate-limited."""
    payload = {"contents": [{"parts": [{"text": prompt}]}]}

    for attempt in range(max_retries + 1):
        try:
            response = requests.post(GEMINI_URL, json=payload, timeout=30)
            data = response.json()
        except Exception as e:
            print("GEMINI ERROR (exception):", e)
            return ""

        if "candidates" in data:
            return data["candidates"][0]["content"]["parts"][0]["text"]

        if response.status_code == 429 and attempt < max_retries:
            wait_time = _extract_retry_delay(data)
            print(f"Rate limited - waiting {wait_time}s then retrying (attempt {attempt + 1}/{max_retries})...")
            time.sleep(wait_time)
            continue

        # Non-429 error, or retries exhausted
        print("GEMINI API ERROR - status:", response.status_code)
        print("GEMINI API ERROR - full response:", data)
        return ""

    return ""


def ask_gemini_json(prompt):
    """Same as ask_gemini, but asks for JSON and parses it into a Python dict/list."""
    full_prompt = prompt + "\n\nRespond with ONLY valid JSON. No markdown, no code fences, no extra text."
    text = ask_gemini(full_prompt)
    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = cleaned.strip("`")
        if cleaned.lower().startswith("json"):
            cleaned = cleaned[4:]
    try:
        return json.loads(cleaned)
    except Exception:
        print("WARN: could not parse JSON from Gemini. Raw text was:\n", text)
        return {}


# ============ LIVE PRICE TOOL (SerpAPI) ============

def extract_price_number(price_str):
    """Turns '₹45,999.00' into 45999 (a number we can do math on)."""
    if not price_str:
        return None
    digits = re.sub(r"[^\d]", "", price_str.split(".")[0])
    return int(digits) if digits else None


ALLOWED_SOURCES = ["amazon", "flipkart", "mdcomputers", "md computers"]


def get_live_prices(query):
    """
    Searches real shopping sites (via SerpAPI) for a product.
    ONLY keeps results from Amazon, Flipkart, or MDComputers - other sellers are ignored.
    Returns list of {title, price, source, link}, sorted cheapest first.
    Filters out used/refurbished/open-box listings - only new items.
    If no SerpAPI key set, returns [] (caller falls back to LLM's estimated price).
    """
    if not SERPAPI_KEY or SERPAPI_KEY == "PASTE_YOUR_SERPAPI_KEY_HERE":
        return []

    params = {
        "engine": "google_shopping",
        "q": query,
        "gl": "in",
        "hl": "en",
        "google_domain": "google.co.in",
        "api_key": SERPAPI_KEY,
    }
    try:
        resp = requests.get("https://serpapi.com/search", params=params, timeout=20)
        data = resp.json()
    except Exception as e:
        print("SERPAPI ERROR:", e)
        return []

    if "error" in data:
        print("SERPAPI ERROR - response:", data["error"])
        return []

    results = []
    for item in data.get("shopping_results", [])[:15]:
        if item.get("second_hand_condition"):  # skip used/refurbished/open-box listings
            continue

        source_name = item.get("source", "").lower()
        if not any(allowed in source_name for allowed in ALLOWED_SOURCES):
            continue  # skip anything that isn't Amazon/Flipkart/MDComputers

        price_num = item.get("extracted_price")  # already a clean number, preferred
        if not price_num:
            price_num = extract_price_number(item.get("price", ""))

        if price_num:
            results.append({
                "title": item.get("title", query),
                "price": int(price_num),
                "source": item.get("source", "unknown"),
                "link": item.get("product_link", "#"),
            })
    results.sort(key=lambda x: x["price"])
    return results


# ============ PLANNER: budget allocation by use-case + priority ============

PRIORITY_WEIGHTS = {
    "gaming": {
        "performance": {"CPU": 18, "GPU": 42, "RAM": 8, "Motherboard": 9, "Storage": 7, "PSU": 8, "Case": 5, "Cooler": 3},
        "balanced":    {"CPU": 20, "GPU": 35, "RAM": 9, "Motherboard": 10, "Storage": 8, "PSU": 9, "Case": 6, "Cooler": 3},
        "value":       {"CPU": 22, "GPU": 28, "RAM": 10, "Motherboard": 12, "Storage": 9, "PSU": 10, "Case": 7, "Cooler": 2},
    },
    "ai_ml": {
        "performance": {"CPU": 16, "GPU": 48, "RAM": 12, "Motherboard": 8, "Storage": 7, "PSU": 6, "Case": 2, "Cooler": 1},
        "balanced":    {"CPU": 18, "GPU": 42, "RAM": 13, "Motherboard": 9, "Storage": 8, "PSU": 7, "Case": 2, "Cooler": 1},
        "value":       {"CPU": 20, "GPU": 35, "RAM": 14, "Motherboard": 10, "Storage": 9, "PSU": 8, "Case": 3, "Cooler": 1},
    },
    "coding": {
        "performance": {"CPU": 35, "GPU": 10, "RAM": 18, "Motherboard": 12, "Storage": 12, "PSU": 8, "Case": 4, "Cooler": 1},
        "balanced":    {"CPU": 32, "GPU": 8, "RAM": 18, "Motherboard": 13, "Storage": 13, "PSU": 9, "Case": 5, "Cooler": 2},
        "value":       {"CPU": 28, "GPU": 5, "RAM": 18, "Motherboard": 15, "Storage": 14, "PSU": 10, "Case": 7, "Cooler": 3},
    },
    "office_general": {
        "performance": {"CPU": 30, "RAM": 15, "Motherboard": 15, "Storage": 15, "PSU": 12, "Case": 10, "Cooler": 3},
        "balanced":    {"CPU": 28, "RAM": 15, "Motherboard": 16, "Storage": 16, "PSU": 13, "Case": 10, "Cooler": 2},
        "value":       {"CPU": 25, "RAM": 14, "Motherboard": 17, "Storage": 17, "PSU": 14, "Case": 11, "Cooler": 2},
    },
    "video_editing": {
        "performance": {"CPU": 30, "GPU": 25, "RAM": 15, "Motherboard": 8, "Storage": 12, "PSU": 6, "Case": 3, "Cooler": 1},
        "balanced":    {"CPU": 28, "GPU": 22, "RAM": 16, "Motherboard": 9, "Storage": 13, "PSU": 7, "Case": 4, "Cooler": 1},
        "value":       {"CPU": 25, "GPU": 18, "RAM": 17, "Motherboard": 10, "Storage": 14, "PSU": 8, "Case": 6, "Cooler": 2},
    },
}


def plan_components(budget, use_case, priority):
    """Decides how much rupee budget goes to each component category."""
    weights = PRIORITY_WEIGHTS[use_case][priority]
    return {comp: round(budget * pct / 100) for comp, pct in weights.items()}


# ============ RESEARCH: pick a real parts list within allocated budget (ONE Gemini call, not 8) ============

def _finalize_component(component_type, info, allocated_budget):
    """Takes a Gemini suggestion {name, price, why} and checks live prices, filling in fallbacks."""
    name = info.get("name", f"Generic {component_type}")
    estimated_price = info.get("price", info.get("estimated_price", allocated_budget))
    why = info.get("why", "")

    live_results = get_live_prices(name)

    # Only trust a live price if it's within a sane range of Gemini's own estimate.
    # Google Shopping search can match the WRONG product (bundle, wrong spec, unrelated
    # item with a similar name) - this guards against that instead of blindly trusting it.
    sane_matches = [r for r in live_results if estimated_price * 0.4 <= r["price"] <= estimated_price * 2.2]

    if sane_matches:
        cheapest = min(sane_matches, key=lambda x: x["price"])
        return {
            "component_type": component_type,
            "name": cheapest["title"],
            "price": cheapest["price"],
            "source": cheapest["source"],
            "link": cheapest["link"],
            "why": why,
        }
    else:
        source_note = "estimated (live match looked wrong, skipped)" if live_results else "estimated (live price unavailable)"
        return {
            "component_type": component_type,
            "name": name,
            "price": estimated_price,
            "source": source_note,
            "link": "#",
            "why": why,
        }


def research_full_build(allocation, use_case, priority):
    """
    ONE Gemini call gets the whole parts list (not 8 separate calls).
    For CPU and GPU specifically, we ask for BOTH brand options (Intel/AMD, NVIDIA/AMD)
    plus a recommendation on which brand suits this priority level and why.
    """
    lines = "\n".join([f"- {comp}: budget up to Indian Rupees {amt}" for comp, amt in allocation.items()])
    prompt = f"""Suggest a complete PC parts list for {use_case}, specifically a "{priority}" priority build
(performance = prioritize raw power, balanced = even spread, value = best price-to-performance),
currently available in India.

IMPORTANT: Only recommend NEW, currently-sold retail components. Never recommend refurbished, used,
open-box, or discontinued/legacy parts.

For CPU: give BOTH an Intel option AND an AMD option within budget, then recommend one for THIS priority
level. Base the reasoning on consistent, defensible criteria: AMD Ryzen generally offers stronger
multi-core value for productivity/multitasking and competitive gaming performance-per-rupee; Intel
generally offers strong per-core clock speed but recent-generation high-end chips have had reported
stability/thermal concerns worth factoring into any "reliability" claim. Do not contradict this framing
between different builds.

For GPU: give BOTH an NVIDIA option AND an AMD option within budget, then recommend one for THIS priority
level. Base the reasoning on consistent criteria: NVIDIA generally offers DLSS/ray-tracing features and
mature drivers; AMD generally offers stronger raw rasterization performance and more VRAM per rupee.

Budgets:
{lines}

Respond ONLY in this exact JSON shape:
{{
  "CPU": {{
    "intel_option": {{"name": "...", "price": <number>, "why": "..."}},
    "amd_option": {{"name": "...", "price": <number>, "why": "..."}},
    "recommended_brand": "intel or amd",
    "recommendation_reason": "one line: who should pick intel, who should pick amd"
  }},
  "GPU": {{
    "nvidia_option": {{"name": "...", "price": <number>, "why": "..."}},
    "amd_option": {{"name": "...", "price": <number>, "why": "..."}},
    "recommended_brand": "nvidia or amd",
    "recommendation_reason": "one line: who should pick nvidia, who should pick amd"
  }},
  "RAM": {{"name": "...", "price": <number>, "why": "..."}},
  "Motherboard": {{"name": "...", "price": <number>, "why": "must match the socket of the recommended CPU brand above"}},
  "Storage": {{"name": "...", "price": <number>, "why": "..."}},
  "PSU": {{"name": "...", "price": <number>, "why": "..."}},
  "Case": {{"name": "...", "price": <number>, "why": "..."}},
  "Cooler": {{"name": "...", "price": <number>, "why": "..."}}
}}"""

    result = ask_gemini_json(prompt)
    if not isinstance(result, dict):
        result = {}

    build = {}

    # CPU - has two brand options, we pick the recommended one but keep both for display
    cpu_data = result.get("CPU", {})
    cpu_brand = cpu_data.get("recommended_brand", "intel")
    cpu_chosen = cpu_data.get(f"{cpu_brand}_option", cpu_data.get("intel_option", {}))
    build["CPU"] = _finalize_component("CPU", cpu_chosen, allocation.get("CPU", 0))
    build["CPU"]["brand_comparison"] = {
        "intel": cpu_data.get("intel_option", {}),
        "amd": cpu_data.get("amd_option", {}),
        "recommended_brand": cpu_brand,
        "reason": cpu_data.get("recommendation_reason", ""),
    }

    # GPU - same pattern, NVIDIA vs AMD
    gpu_data = result.get("GPU", {})
    gpu_brand = gpu_data.get("recommended_brand", "nvidia")
    gpu_chosen = gpu_data.get(f"{gpu_brand}_option", gpu_data.get("nvidia_option", {}))
    build["GPU"] = _finalize_component("GPU", gpu_chosen, allocation.get("GPU", 0))
    build["GPU"]["brand_comparison"] = {
        "nvidia": gpu_data.get("nvidia_option", {}),
        "amd": gpu_data.get("amd_option", {}),
        "recommended_brand": gpu_brand,
        "reason": gpu_data.get("recommendation_reason", ""),
    }

    # Everything else - single suggestion, no brand split needed
    for component in ["RAM", "Motherboard", "Storage", "PSU", "Case", "Cooler"]:
        if component in allocation:
            info = result.get(component, {})
            build[component] = _finalize_component(component, info, allocation.get(component, 0))

    return build


# ============ COMPATIBILITY CHECK (Gemini as critic-agent) ============

def check_compatibility(build):
    parts_list = "\n".join([f"- {c}: {info['name']}" for c, info in build.items()])
    prompt = f"""Review this PC parts list for compatibility issues (socket mismatch, insufficient PSU wattage,
RAM type mismatch, case size issues etc):

{parts_list}

Respond ONLY in JSON: {{"compatible": true/false, "issues": ["issue1", "issue2"], "recommended_psu_watts": <number>}}"""
    result = ask_gemini_json(prompt)
    return {
        "compatible": result.get("compatible", True),
        "issues": result.get("issues", []),
        "recommended_psu_watts": result.get("recommended_psu_watts", 0),
    }


def revise_build_for_compatibility(build, issues, use_case):
    """
    Takes the current build + the compatibility issues found, asks Gemini to fix
    ONLY the problematic component(s) (e.g. swap a single RAM stick for a proper dual-channel kit),
    keeping everything else the same. This is the 'critic -> revise' loop in action.
    """
    build_desc = "\n".join([f"- {comp}: {info['name']} (₹{info['price']})" for comp, info in build.items()])
    issues_desc = "\n".join([f"- {issue}" for issue in issues])

    prompt = f"""This PC build for {use_case} has compatibility issues.

CURRENT BUILD:
{build_desc}

ISSUES FOUND:
{issues_desc}

Fix ONLY the component(s) that need to change to resolve these issues, at a similar price to what
they're replacing. Do not touch components that aren't causing an issue.

Respond ONLY in JSON, with ONE key per component you are changing:
{{"ComponentName": {{"name": "new brand and model", "price": <number>, "why": "what was fixed and how"}}}}"""

    fixes = ask_gemini_json(prompt)
    if not isinstance(fixes, dict) or not fixes:
        return build, []

    updated_build = dict(build)
    changed = []
    for component, fix_info in fixes.items():
        if component in updated_build and isinstance(fix_info, dict):
            old_info = updated_build[component]
            new_info = _finalize_component(component, fix_info, fix_info.get("price", old_info["price"]))
            if "brand_comparison" in old_info:
                new_info["brand_comparison"] = old_info["brand_comparison"]
            updated_build[component] = new_info
            changed.append(f"{component}: {old_info['name']} -> {new_info['name']} ({fix_info.get('why', '')})")

    return updated_build, changed


# ============ CRITIC: does it fit budget, and is it CLOSE to budget? ============

def critic_review(build, total_budget):
    total_price = sum(item["price"] for item in build.values())
    max_acceptable = total_budget * 1.02   # allow up to ~2% over (e.g. 60000 -> up to 61200)
    min_acceptable = total_budget * 0.93   # don't want to leave more than ~7% of budget unused

    return {
        "total_price": total_price,
        "within_budget": total_price <= max_acceptable,
        "close_enough": min_acceptable <= total_price <= max_acceptable,
        "too_far_under": total_price < min_acceptable,
        "difference": total_budget - total_price,
    }


# ============ MAIN AGENT LOOP: plan -> research -> critic -> retry ============

def build_pc(budget, use_case, priority, max_retries=5, max_compat_fixes=2):
    trace = []
    allocation = plan_components(budget, use_case, priority)
    trace.append(f"PLANNER: split budget ₹{budget} across {len(allocation)} components ({priority} priority)")

    scale = 1.0
    best_build, best_review = None, None

    for attempt in range(1, max_retries + 1):
        scaled_allocation = {c: max(500, round(a * scale)) for c, a in allocation.items()}
        build = research_full_build(scaled_allocation, use_case, priority)
        trace.append(f"RESEARCH (attempt {attempt}): got {len(build)} components in a single batched call")
        for component, info in build.items():
            trace.append(f"    {component} -> {info['name']} (₹{info['price']})")
            if "brand_comparison" in info:
                bc = info["brand_comparison"]
                trace.append(f"        (brand comparison -> recommended: {bc['recommended_brand'].upper()} | reason: {bc['reason']})")

        review = critic_review(build, budget)
        if review["close_enough"]:
            status = "close to budget - good fit"
        elif review["too_far_under"]:
            status = f"too far UNDER budget (only using ₹{review['total_price']} of ₹{budget}) - scaling up"
        else:
            status = f"OVER budget by ₹{-review['difference']} - scaling down"
        trace.append(f"CRITIC (attempt {attempt}): total ₹{review['total_price']} vs budget ₹{budget} -> {status}")

        # Keep track of the BEST attempt seen so far - never just use whatever the LAST
        # attempt happened to be, since scaling can overshoot on a later try.
        is_over = review["total_price"] > budget * 1.02
        if best_review is None:
            best_build, best_review = build, review
        else:
            best_is_over = best_review["total_price"] > budget * 1.02
            if best_is_over and not is_over:
                best_build, best_review = build, review  # any non-over beats any over
            elif is_over == best_is_over:
                # same category (both over or both fine) - keep whichever is closer to budget
                if abs(review["total_price"] - budget) < abs(best_review["total_price"] - budget):
                    best_build, best_review = build, review

        if review["close_enough"]:
            break

        # Scale toward 99% of budget (small buffer) proportionally, whichever direction is needed
        target = budget * 0.99
        if review["total_price"] > 0:
            scale = scale * (target / review["total_price"])

    build, review = best_build, best_review
    if not review["close_enough"]:
        trace.append(f"FINAL SELECTION: none hit the ideal range in {max_retries} tries - using the closest attempt (₹{review['total_price']})")

    # Compatibility fix-and-recheck loop - the agent detects issues AND fixes them, not just reports them
    compat = check_compatibility(build)
    fix_attempt = 0
    while compat["issues"] and fix_attempt < max_compat_fixes:
        fix_attempt += 1
        trace.append(f"COMPATIBILITY (check {fix_attempt}): issues found -> {', '.join(compat['issues'])}")
        trace.append(f"REVISING (attempt {fix_attempt}): asking agent to fix the flagged issue(s)...")

        build, changed = revise_build_for_compatibility(build, compat["issues"], use_case)
        if not changed:
            trace.append("REVISE: no valid fix returned, stopping fix attempts")
            break
        for change in changed:
            trace.append(f"    FIXED -> {change}")

        review = critic_review(build, budget)
        trace.append(f"CRITIC (post-fix budget check): total ₹{review['total_price']} vs budget ₹{budget} -> "
                      f"{'within budget' if review['within_budget'] else 'OVER by ₹' + str(-review['difference'])}")

        compat = check_compatibility(build)

    if compat["issues"]:
        trace.append(f"COMPATIBILITY: issues remain after {fix_attempt} fix attempt(s) -> {', '.join(compat['issues'])}")
    else:
        suffix = f" (fixed after {fix_attempt} revision(s))" if fix_attempt > 0 else ""
        trace.append(f"COMPATIBILITY: no issues found{suffix}")

    return {
        "priority": priority,
        "build": build,
        "total_price": review["total_price"],
        "within_budget": review["within_budget"],
        "compatibility": compat,
        "trace": trace,
    }


# ============ LAPTOP RECOMMENDATION ============

def recommend_laptops(budget, use_case):
    prompt = f"""Suggest 3 specific laptop models good for {use_case}, budget around Indian Rupees {budget},
currently available in India. Respond ONLY as a JSON list:
[{{"name": "brand and model", "specs": "short spec summary", "estimated_price": <number>, "why": "one line reason"}}]"""

    laptops = ask_gemini_json(prompt)
    if not isinstance(laptops, list):
        laptops = []

    final = []
    for laptop in laptops:
        name = laptop.get("name", "Unknown laptop")
        live = get_live_prices(name)
        if live:
            cheapest = live[0]
            laptop["price"] = cheapest["price"]
            laptop["source"] = cheapest["source"]
            laptop["link"] = cheapest["link"]
        else:
            laptop["price"] = laptop.get("estimated_price", budget)
            laptop["source"] = "estimated (live price unavailable)"
            laptop["link"] = "#"
        final.append(laptop)

    final.sort(key=lambda x: x["price"])
    return final


# ============ BRAND RELIABILITY NOTES ============

def get_brand_reliability(category):
    """Single category version - used for laptops."""
    prompt = f"In 3-4 short bullet points, give pros and cons of the top 3 brands for {category} in the Indian market, focused on reliability and build quality."
    return ask_gemini(prompt)


def get_all_brand_reliability(categories):
    """Batched version - gets pros/cons for MULTIPLE categories in ONE call instead of one call each."""
    cats_str = ", ".join(categories)
    prompt = f"""For each of these PC component categories: {cats_str}
Give 2-3 short bullet points on pros and cons of the top 2-3 brands in the Indian market, focused on reliability and build quality.
Use a clear heading for each category (e.g. "CPU:", "GPU:") so the sections are easy to tell apart."""
    return ask_gemini(prompt)


# ============ TOP-LEVEL ORCHESTRATOR ============

def generate_full_recommendation(budget, use_case, device_type="both"):
    trace_all = []
    pc_variants = {}
    laptops = []
    brand_notes = {}

    if device_type in ("pc", "both"):
        for priority in ["performance", "balanced", "value"]:
            result = build_pc(budget, use_case, priority)
            pc_variants[priority] = result
            trace_all.extend(result["trace"])
        brand_notes["Components"] = get_all_brand_reliability(["CPU", "GPU", "RAM", "PSU"])

    if device_type in ("laptop", "both"):
        laptops = recommend_laptops(budget, use_case)
        brand_notes["Laptop"] = get_brand_reliability("laptop brands (Dell, HP, Lenovo, Asus)")

    return {
        "budget": budget,
        "use_case": use_case,
        "device_type": device_type,
        "pc_variants": pc_variants,
        "laptops": laptops,
        "brand_notes": brand_notes,
        "trace": trace_all,
    }


if __name__ == "__main__":
    # Quick manual test
    result = generate_full_recommendation(60000, "gaming", "pc")
    print(json.dumps(result, indent=2))
