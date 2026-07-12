#!/usr/bin/env python3
import sys
import re
import urllib.request
import json

# Fetch models.dev api.json
def fetch_model_data():
    url = "https://models.dev/api.json"
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0"})
    try:
        with urllib.request.urlopen(req) as response:
            return json.loads(response.read().decode())
    except Exception as e:
        print(f"Error fetching data from models.dev: {e}", file=sys.stderr)
        sys.exit(1)

def parse_value(val_str):
    val_str = val_str.strip().upper()
    if not val_str or val_str == "0":
        return 0.0
    multiplier = 1.0
    if val_str.endswith("M"):
        multiplier = 1_000_000.0
        val_str = val_str[:-1]
    elif val_str.endswith("K"):
        multiplier = 1_000.0
        val_str = val_str[:-1]
    elif val_str.endswith("B"):
        multiplier = 1_000_000_000.0
        val_str = val_str[:-1]
    try:
        return float(val_str) * multiplier
    except ValueError:
        return 0.0

def parse_stats(input_text):
    # Regex to find model usage section
    # Example format:
    # │ nergzdrouter/google/gemini-3.1-pro                     │
    # │  Messages                                          808 │
    # │  Input Tokens                                     7.8M │
    # │  Output Tokens                                   65.3K │
    # │  Cache Read                                     118.1M │
    # │  Cache Write                                         0 │
    
    # We find all blocks between boxes or borders
    # Let's extract line-by-line
    lines = [line.strip() for line in input_text.splitlines()]
    
    models = []
    current_model = None
    
    in_model_usage = False
    for line in lines:
        if "MODEL USAGE" in line:
            in_model_usage = True
            continue
        if in_model_usage and ("TOOL USAGE" in line or "OVERVIEW" in line or "COST & TOKENS" in line):
            # Left the model usage section
            in_model_usage = False
            
        if not in_model_usage:
            continue
            
        # Match model header line: │ nergzdrouter/google/gemini-3.1-pro                     │
        # Match lines like │  Input Tokens                                     7.8M │
        m_border = re.match(r"^│\s*([a-zA-Z0-9_\-\.\/]+)\s*│$", line)
        if m_border:
            name = m_border.group(1).strip()
            # If it doesn't look like a property line, it's a new model
            if not any(prop in name for prop in ["Messages", "Input Tokens", "Output Tokens", "Cache Read", "Cache Write", "Cost"]):
                current_model = {
                    "full_name": name,
                    "messages": 0,
                    "input_tokens": 0.0,
                    "output_tokens": 0.0,
                    "cache_read": 0.0,
                    "cache_write": 0.0
                }
                models.append(current_model)
                continue
                
        if current_model:
            # Check for property values
            # Format: │  Input Tokens                                     7.8M │
            m_prop = re.match(r"^│\s*([^│]+?)\s{2,}([^\s│]+)\s*│$", line)
            if m_prop:
                prop_name = m_prop.group(1).strip()
                prop_val = m_prop.group(2).strip()
                
                if "Messages" in prop_name:
                    current_model["messages"] = int(parse_value(prop_val))
                elif "Input Tokens" in prop_name:
                    current_model["input_tokens"] = parse_value(prop_val)
                elif "Output Tokens" in prop_name:
                    current_model["output_tokens"] = parse_value(prop_val)
                elif "Cache Read" in prop_name:
                    current_model["cache_read"] = parse_value(prop_val)
                elif "Cache Write" in prop_name:
                    current_model["cache_write"] = parse_value(prop_val)
                    
    return models

def find_model_pricing(model_name, providers_data):
    # Strip any router/provider prefix if there is one (e.g. nergzdrouter/google/gemini-3.1-pro -> gemini-3.1-pro)
    parts = model_name.split("/")
    candidates = []
    # Candidates could be:
    # 1. The full last part (e.g., "gemini-3.1-pro")
    # 2. The last two parts (e.g., "google/gemini-3.1-pro")
    # 3. Exact match
    candidates.append(parts[-1].lower())
    if len(parts) >= 2:
        candidates.append(f"{parts[-2]}/{parts[-1]}".lower())
        candidates.append(parts[-1].replace("-thinking", "").lower())
        candidates.append(parts[-1].replace("-preview", "").lower())
    
    # First pass: look for exact matches
    for prov_key, prov_val in providers_data.items():
        if not isinstance(prov_val, dict) or "models" not in prov_val:
            continue
        for model_key, model_val in prov_val["models"].items():
            m_id = model_val.get("id", "").lower()
            m_name = model_val.get("name", "").lower()
            
            for cand in candidates:
                if cand == m_id or cand == m_name:
                    cost_info = model_val.get("cost", {})
                    if cost_info:
                        return model_val
                        
    # Second pass: fall back to partial matches
    for prov_key, prov_val in providers_data.items():
        if not isinstance(prov_val, dict) or "models" not in prov_val:
            continue
        for model_key, model_val in prov_val["models"].items():
            m_id = model_val.get("id", "").lower()
            m_name = model_val.get("name", "").lower()
            
            for cand in candidates:
                if cand in m_id or m_id in cand:
                    cost_info = model_val.get("cost", {})
                    if cost_info:
                        return model_val
    
    return None

def main():
    if len(sys.argv) > 1:
        # Read from file
        try:
            with open(sys.argv[1], 'r') as f:
                input_text = f.read()
        except Exception as e:
            print(f"Error reading file {sys.argv[1]}: {e}", file=sys.stderr)
            sys.exit(1)
    else:
        # Read from stdin
        if sys.stdin.isatty():
            print("Usage: python3 estimate_cost.py [stats_file] or pipe input into it.")
            sys.exit(1)
        input_text = sys.stdin.read()
        
    models = parse_stats(input_text)
    if not models:
        print("No models found in the input stats.", file=sys.stderr)
        sys.exit(1)
        
    providers_data = fetch_model_data()
    
    print("┌──────────────────────────────────────────────────────────────────────────────┐")
    print("│                          MODEL COST ESTIMATION                               │")
    print("├──────────────────────────────────────────────────────────────────────────────┤")
    
    total_est_cost = 0.0
    for model in models:
        pricing = find_model_pricing(model["full_name"], providers_data)
        
        print(f" Model: {model['full_name']}")
        print(f"  Usage: Messages={model['messages']}, Input={model['input_tokens']:.1f}, Output={model['output_tokens']:.1f}, Cache Read={model['cache_read']:.1f}")
        
        if pricing:
            cost_info = pricing.get("cost", {})
            # Pricing in models.dev is per 1M tokens (e.g. $1.5 per 1M tokens)
            input_rate = cost_info.get("input", 0.0) / 1_000_000.0
            output_rate = cost_info.get("output", 0.0) / 1_000_000.0
            cache_read_rate = cost_info.get("cache_read", 0.0) / 1_000_000.0
            cache_write_rate = cost_info.get("cache_write", 0.0) / 1_000_000.0
            
            in_cost = model["input_tokens"] * input_rate
            out_cost = model["output_tokens"] * output_rate
            cr_cost = model["cache_read"] * cache_read_rate
            cw_cost = model["cache_write"] * cache_write_rate
            
            model_cost = in_cost + out_cost + cr_cost + cw_cost
            total_est_cost += model_cost
            
            print(f"  Matched: {pricing.get('name')} (ID: {pricing.get('id')})")
            print(f"  Rates (per 1M): Input=${cost_info.get('input', 0.0):.4f}, Output=${cost_info.get('output', 0.0):.4f}, Cache Read=${cost_info.get('cache_read', 0.0):.4f}")
            print(f"  Est Cost: ${model_cost:.4f} (Input: ${in_cost:.4f}, Output: ${out_cost:.4f}, Cache Read: ${cr_cost:.4f})")
        else:
            print("  Matched: [No pricing info found in models.dev]")
            print("  Est Cost: Unknown")
            
        print("├──────────────────────────────────────────────────────────────────────────────┤")
        
    print(f"│ Total Estimated Cost: ${total_est_cost:.4f}                                                 │")
    print("└──────────────────────────────────────────────────────────────────────────────┘")

if __name__ == "__main__":
    main()
