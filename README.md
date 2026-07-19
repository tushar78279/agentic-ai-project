# PC & Laptop Build Advisor - Agentic AI

An agentic AI system that plans, researches, checks compatibility, and **revises its own PC build**
to fit a given budget - built for a college Agentic AI project.

## Why this is "agentic" (not just a chatbot)

Most AI demos are a single prompt -> single response. This system runs a genuine
**plan -> research -> critic -> revise loop**:

1. **Planner** - splits the budget across components (CPU, GPU, RAM, etc.) based on use-case and priority
2. **Research** - asks the LLM for real components within each budget slice, cross-checks live prices
3. **Critic (budget)** - checks if the total fits the budget; if not, it rescales and retries automatically
4. **Critic (compatibility)** - reviews the parts list for issues (socket mismatch, PSU wattage, etc.)
5. **Revise** - if an issue is found, the agent fixes ONLY the broken part and re-checks - without being told how

The full reasoning trace (every step the agent took) is visible in the UI, so you can see the loop happen live.

## Tech stack

- **Python** - all agent logic (`agent.py`)
- **Flask** - web backend, server-side rendered (no JavaScript needed)
- **Gemini API** - the LLM doing the planning/research/critique
- **SerpAPI** (optional) - live prices from Amazon, Flipkart, MDComputers

## Screenshots
   
   ![Performance Build](input1.png)
   ![Balanced Build](output1.png)
   ![Balanced Build](output2.png)
   ![Balanced Build](output3.png)

## Setup

1. Clone this repo
2. Install dependencies:
   ```
   pip install -r requirements.txt
   ```
3. Copy `config.example.py` to `config.py`:
   ```
   copy config.example.py config.py
   ```
4. Open `config.py` and paste your own keys:
   - Gemini API key (free): https://aistudio.google.com/apikey
   - SerpAPI key (optional, for live prices): https://serpapi.com/users/sign_up
5. Run the app:
   ```
   python app.py
   ```
6. Open `http://127.0.0.1:5000` in your browser

## Project structure

```
pc_agent_project/
├── agent.py              # Core agent logic (planner, research, critic, revise loop)
├── app.py                # Flask backend
├── config.py              # Your API keys (not committed - see config.example.py)
├── config.example.py      # Template showing what config.py should contain
├── requirements.txt
├── templates/
│   ├── index.html         # Input form
│   └── results.html       # Results page with reasoning trace
└── static/
    └── style.css
```
