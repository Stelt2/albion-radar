import gradio as gr
from transformers import AutoTokenizer, AutoModelForSeq2SeqLM
import torch

print("Loading Opus-MT Russian-to-English model...")
model_name = "Helsinki-NLP/opus-mt-ru-en"

tokenizer = AutoTokenizer.from_pretrained(model_name)
model = AutoModelForSeq2SeqLM.from_pretrained(model_name)

device = "cuda" if torch.cuda.is_available() else "cpu"
model.to(device)
print(f"Model loaded successfully on {device.upper()}!")

def translate_ru_en(text):
    if not text or not text.strip():
        return ""
    
    # Tokenize the entire text block at once (up to the model's absolute limit of 512 tokens)
    inputs = tokenizer(
        text, 
        return_tensors="pt", 
        padding=True, 
        truncation=True, 
        max_length=512
    ).to(device)
    
    # Generate full-context translation using beam search
    translated_tokens = model.generate(
        **inputs, 
        num_beams=5,             # Better search quality for context
        max_length=512,          # Allow longer output length for full blocks
        min_length=1,
        early_stopping=True
    )
    
    # Decode the full generated token sequence back to text
    return tokenizer.decode(translated_tokens[0], skip_special_tokens=True)

# Set up the Gradio Web UI
demo = gr.Interface(
    fn=translate_ru_en,
    inputs=gr.Textbox(lines=8, label="Russian Text (Full Context)", placeholder="Вставьте полный текст на русском языке здесь..."),
    outputs=gr.Textbox(lines=8, label="English Translation"),
    title="Opus-MT Russian to English Translator",
    description="Translating full text blocks with context preservation."
)

if __name__ == "__main__":
    demo.launch()