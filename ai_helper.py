
async def call_ai_provider(provider: str, model: str, api_key: str, system_prompt: str, user_message: str, context: str) -> str:
    """Unified function to call different AI providers."""
    full_prompt = f"{system_prompt}\n\nContext: {context}\n\nUser: {user_message}"
    
    try:
        async with httpx.AsyncClient(timeout=60.0) as client:
            if provider == 'ollama':
                url = "http://localhost:11434/api/generate"
                response = await client.post(
                    url,
                    json={
                        "model": model,
                        "prompt": full_prompt,
                        "stream": False,
                        "options": {"temperature": 0.7, "num_predict": 2048}
                    }
                )
                result = response.json()
                if "response" in result:
                    return result["response"]
                return f"Lỗi Ollama: {result.get('error', 'Unknown error')}"
                
            elif provider == 'gemini':
                url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
                response = await client.post(
                    url,
                    headers={"Content-Type": "application/json"},
                    json={
                        "contents": [{"parts": [{"text": full_prompt}]}],
                        "generationConfig": {"temperature": 0.7, "maxOutputTokens": 2048}
                    }
                )
                result = response.json()
                if "candidates" in result and result["candidates"]:
                    return result["candidates"][0]["content"]["parts"][0]["text"]
                return f"Lỗi Gemini: {result.get('error', {}).get('message', 'Unknown error')}"

            elif provider == 'openai':
                url = "https://api.openai.com/v1/chat/completions"
                response = await client.post(
                    url,
                    headers={"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"},
                    json={
                        "model": model,
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": f"Context: {context}\n\n{user_message}"}
                        ],
                        "temperature": 0.7
                    }
                )
                result = response.json()
                if "choices" in result and result["choices"]:
                    return result["choices"][0]["message"]["content"]
                return f"Lỗi OpenAI: {result.get('error', {}).get('message', 'Unknown error')}"

            elif provider == 'anthropic':
                url = "https://api.anthropic.com/v1/messages"
                response = await client.post(
                    url,
                    headers={"x-api-key": api_key, "anthropic-version": "2023-06-01", "Content-Type": "application/json"},
                    json={
                        "model": model,
                        "messages": [
                            {"role": "user", "content": f"{system_prompt}\n\nContext: {context}\n\n{user_message}"}
                        ],
                        "max_tokens": 2048
                    }
                )
                result = response.json()
                if "content" in result and result["content"]:
                    return result["content"][0]["text"]
                return f"Lỗi Anthropic: {result.get('error', {}).get('message', 'Unknown error')}"

            else:
                return "Provider không hợp lệ."
                
    except Exception as e:
        return f"Lỗi kết nối AI System: {str(e)}"
