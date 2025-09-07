# code_analyzer_pro.py
from transformers import AutoModelForCausalLM, AutoTokenizer, StoppingCriteria
import torch
import warnings
import os

# 1. Configuration ---------------------------------------------------
MODEL_NAME = "deepseek-ai/deepseek-coder-6.7b-instruct"
CACHE_DIR = os.path.expanduser("~/.cache/huggingface/hub")
DEVICE = "mps" if torch.backends.mps.is_available() else "cuda" if torch.cuda.is_available() else "cpu"

# 2. Paramètres avancés -----------------------------------------------
GENERATION_CONFIG = {
    "max_new_tokens": 600,
    "temperature": 0.3,
    "top_p": 0.95,
    "repetition_penalty": 1.2,
    "do_sample": True
}

# 3. Critère d'arrêt intelligent --------------------------------------
class CodeStoppingCriteria(StoppingCriteria):
    def __init__(self, tokenizer):
        self.tokenizer = tokenizer
        self.stop_sequences = ["\n```", "\n#", "\n\n\n"]
        
    def __call__(self, input_ids, scores, **kwargs):
        decoded = self.tokenizer.decode(input_ids[0][-20:])
        return any(seq in decoded for seq in self.stop_sequences)

# 4. Chargement intelligent du modèle ---------------------------------
def load_model():
    """Charge le modèle une seule fois avec gestion du cache"""
    global model, tokenizer
    
    if not hasattr(load_model, "loaded"):
        print(f"⚡ Initialisation du modèle (uniquement au premier lancement)...")
        
        model = AutoModelForCausalLM.from_pretrained(
            MODEL_NAME,
            device_map=DEVICE,
            torch_dtype=torch.float16,
            trust_remote_code=True,
            low_cpu_mem_usage=True,

        )
        
        tokenizer = AutoTokenizer.from_pretrained(
            MODEL_NAME,
            padding_side="left",
            trust_remote_code=True
        )
        
        # Optimisations finales
        if DEVICE == "mps":
            torch.mps.empty_cache()
            model = model.eval().to(DEVICE)
        elif DEVICE == "cuda":
            model = model.eval().half()
            
        load_model.loaded = True

# 5. Fonction d'analyse -----------------------------------------------
def analyze_code(code: str):
    """Analyse un code avec gestion de mémoire et formatage"""
    try:
        # Prompt structuré
        prompt = f"""Analysez ce code Python en 4 parties :

1. Bugs potentiels 🐛: 
2. Optimisations possibles ⚡: 
3. Complexité algorithmique (Big O) 📈: 
4. Version améliorée 💡:

```python
{code}
```"""
        
        inputs = tokenizer(
            prompt,
            return_tensors="pt",
            max_length=1024,
            truncation=True
        ).to(DEVICE)
        
        # Génération avec suivi de progression
        with torch.no_grad():
            outputs = model.generate(
                **inputs,
                **GENERATION_CONFIG,
                stopping_criteria=[CodeStoppingCriteria(tokenizer)]
            )
            
        # Post-traitement
        analysis = tokenizer.decode(outputs[0], skip_special_tokens=True)
        return analysis.split("```python")[0].strip()
    
    except RuntimeError as e:
        print(f"⚠️ Erreur : {str(e)[:200]}")
        return None

# 6. Interface utilisateur --------------------------------------------
if __name__ == "__main__":
    # Désactive les warnings inutiles
    warnings.filterwarnings("ignore")
    
    # Charge le modèle une seule fois
    load_model()
    
    # Exemple d'utilisation
    sample_code = """
    def factorial(n):
        if n == 0:
            return 1
        else:
            return n * factorial(n-1)
    """
    
    print("\n" + "="*80)
    print("📝 Code original:\n" + sample_code.strip())
    print("="*80)
    
    analysis = analyze_code(sample_code)
    
    if analysis:
        print("\n✅ Rapport d'analyse:")
        print("-"*80)
        print(analysis)
        print("="*80)
    else:
        print("\n❌ Échec de l'analyse")

    # Garde le modèle en mémoire pour les analyses suivantes
    while True:
        try:
            user_code = input("\nEntrez du code à analyser (ou Ctrl+C pour quitter):\n>>> ")
            print("\n" + "="*80)
            print(analyze_code(user_code))
            print("="*80)
        except KeyboardInterrupt:
            print("\n🛑 Arrêt du programme")
            break