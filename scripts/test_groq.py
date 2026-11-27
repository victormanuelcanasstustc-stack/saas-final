import os
from dotenv import load_dotenv
from groq import Groq

load_dotenv()

api_key = os.getenv("GROQ_API_KEY")
model = os.getenv("GROQ_MODEL", "openai/gpt-oss-20b")

if not api_key:
    print("ERROR: No se encontró GROQ_API_KEY en .env")
    raise SystemExit(1)

try:
    client = Groq(api_key=api_key)
    response = client.chat.completions.create(
        model=model,
        messages=[
            {"role": "user", "content": "Responde únicamente: conexión correcta"}
        ],
        max_completion_tokens=40,
    )
    print("Conexión con Groq: CORRECTA")
    print("Modelo:", model)
    print("Respuesta:", response.choices[0].message.content)

except Exception as error:
    print("No se pudo completar la prueba.")
    print("Tipo de error:", type(error).__name__)
    status = getattr(error, "status_code", None)
    if status:
        print("Código HTTP:", status)
    print("Revisaremos la configuración sin mostrar la clave.")
