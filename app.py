"""
Flask Backend - connects the web form to agent.py
====================================================
No JavaScript needed here - the form submits normally (POST),
Flask runs the agent, and renders the result as a new page.
"""

from flask import Flask, render_template, request
import agent

app = Flask(__name__)


@app.route("/", methods=["GET"])
def home():
    """Shows the input form (budget, use-case, device type)."""
    return render_template("index.html")


@app.route("/recommend", methods=["POST"])
def recommend():
    """
    Form submits here. We read the inputs, run the agent, and show results.
    """
    # --- Read and validate form inputs ---
    budget_raw = request.form.get("budget", "").strip()
    use_case = request.form.get("use_case", "gaming")
    device_type = request.form.get("device_type", "both")

    error = None
    budget = None

    if not budget_raw.isdigit():
        error = "Please enter a valid budget (numbers only)."
    else:
        budget = int(budget_raw)
        if budget < 10000:
            error = "Budget too low - please enter at least ₹10,000 for a meaningful recommendation."
        elif budget > 500000:
            error = "Budget seems unusually high - please double check (max ₹5,00,000 supported)."

    if error:
        return render_template("index.html", error=error)

    # --- Run the agent (this is where planner -> research -> critic -> revise all happens) ---
    result = agent.generate_full_recommendation(budget, use_case, device_type)

    return render_template("results.html", result=result)


if __name__ == "__main__":
    app.run(debug=True)
