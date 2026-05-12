import requests
import sys

try:
    print("Testing Root URL...")
    r = requests.get("http://localhost:8000/")
    print(f"Root Status: {r.status_code}")
    print(f"Root Content: {r.text[:100]}")
except Exception as e:
    print(f"Root Request Failed: {e}")

try:
    print("\nTesting Login...")
    payload = {"email": "admin", "password": "123"}
    r = requests.post("http://localhost:8000/auth/login", json=payload)
    print(f"Login Status: {r.status_code}")
    print(f"Login Response: {r.text}")
except Exception as e:
    print(f"Login Request Failed: {e}")
