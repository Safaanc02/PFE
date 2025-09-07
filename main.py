from flask import Flask, request, jsonify , make_response, send_file, send_from_directory
from flask_cors import CORS
from flask_pymongo import PyMongo
from passlib.hash import bcrypt
from pymongo import MongoClient
from bson import ObjectId
from flask_mail import Mail, Message
from datetime import datetime, timezone
import subprocess
import traceback
import uuid
import os
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.enums import TA_LEFT
from reportlab.lib.pagesizes import A4
from reportlab.lib.units import cm
from flask import send_file
from io import BytesIO


app = Flask(__name__)
CORS(app, resources={r"/*": {"origins": "http://localhost:5173"}}, supports_credentials=True)

# === Config Mail ===
app.config['MAIL_SERVER'] = 'smtp.gmail.com'
app.config['MAIL_PORT'] = 587
app.config['MAIL_USERNAME'] = os.getenv("SMTP_USER")
app.config['MAIL_PASSWORD'] = os.getenv("SMTP_PASS")
app.config['MAIL_USE_TLS'] = True
app.config['MAIL_USE_SSL'] = False
mail = Mail(app)

# === Config MongoDB ===
app.config["MONGO_URI"] = "mongodb://localhost:27017/codeanalyzer"
mongo = PyMongo(app)
client = MongoClient("mongodb://localhost:27017/")
db = client.codeanalyzer

users_collection = db.users
conversations_collection = db.conversations
messages_collection = db.messages

# === Prompts IA ===
PROMPTS = {
    "correction": "Essaye d’améliorer ce code sans donner d’explication. Juste une version un peu plus propre :\n\n",
    "analyse": "Fais une petite analyse simple de ce code. Dis ce que tu comprends et propose des pistes pour l’améliorer :\n\n",
    "complexité": "Devine la complexité si tu peux, et propose une idée pour rendre le code plus rapide ou plus simple :\n\n",
    "sécurité": "Repère s’il y a des trucs pas très safe dans ce code. Tu peux proposer une amélioration aussi :\n\n"
}


OLLAMA_MODEL = "mon-modele"

# === Définir un mot de passe (via lien reçu) ===
@app.route("/set-password/<token>", methods=["POST"])
def set_password(token):
    data = request.get_json()
    new_password = data.get("password")

    user = users_collection.find_one({"token": token})
    if not user:
        return jsonify({"error": "Lien invalide ou expiré"}), 404

    hashed_pw = bcrypt.hash(new_password)
    users_collection.update_one(
        {"_id": user["_id"]},
        {
            "$set": {"password": hashed_pw, "password_set": True},
            "$unset": {"token": ""}
        }
    )

    return jsonify({"message": "Mot de passe défini avec succès."})


# === Signup classique ===
@app.route("/signup", methods=["POST"])
def signup():
    data = request.get_json()
    email, username, password = data.get("email"), data.get("username"), data.get("password")

    if not email or not username or not password:
        return jsonify({"error": "Champs manquants"}), 400

    if users_collection.find_one({"email": email}):
        return jsonify({"error": "Email déjà utilisé"}), 400

    hashed_pw = bcrypt.hash(password)
    users_collection.insert_one({
        "email": email,
        "username": username,
        "password": hashed_pw,
        "password_set": True,
        "created_at": datetime.utcnow()
    })

    return jsonify({"message": "Utilisateur inscrit"}), 201


# === Login ===
@app.route("/login", methods=["POST"])
def login():
    data = request.json
    email = data.get("email")
    password = data.get("password")

    user = users_collection.find_one({"email": email})
    if not user:
        return jsonify({"error": "Utilisateur non trouvé"}), 404

    if "password" not in user or not user.get("password_set", False):
        return jsonify({"error": "Ce compte utilise Google ou n’a pas encore de mot de passe défini."}), 403

    if password and bcrypt.verify(password, user["password"]):
        return jsonify({
            "id": str(user["_id"]),
            "username": user["username"],
            "email": user["email"]
        })

    return jsonify({"error": "Mot de passe incorrect"}), 401

@app.route("/google-login", methods=["POST"])
def google_login():
    data = request.get_json()
    email = data.get("email")

    if not email:
        return jsonify({"error": "Email manquant"}), 400

    user = users_collection.find_one({"email": email})
    if not user:
        return jsonify({"error": "Utilisateur non trouvé"}), 404

    return jsonify({
        "id": str(user["_id"]),
        "username": user.get("username"),
        "email": user.get("email")
    }), 200



# === Signup via Google ===
@app.route("/google-signup", methods=["POST"])
def google_signup():
    data = request.get_json()
    email = data.get("email")
    username = data.get("username")

    if not email or not username:
        return jsonify({"error": "Champs manquants"}), 400

    existing = users_collection.find_one({"email": email})
    if existing:
        return jsonify({
            "message": "Déjà inscrit",
            "id": str(existing["_id"]),
            "username": existing.get("username"),
            "email": existing.get("email")
        }), 200

    token = str(uuid.uuid4())
    result = users_collection.insert_one({
        "email": email,
        "username": username,
        "created_at": datetime.utcnow(),
        "password_set": False,
        "token": token
    })

    # ➕ Envoi mail avec lien
    link = f"http://localhost:5173/set-password/{token}"
    msg = Message("Définir votre mot de passe",
                  sender=app.config['MAIL_USERNAME'],
                  recipients=[email])
    msg.body = f"Bonjour {username},\n\nCliquez sur le lien suivant pour définir un mot de passe :\n{link}"
    mail.send(msg)

    return jsonify({
        "message": "Inscrit",
        "id": str(result.inserted_id),
        "username": username,
        "email": email
    }), 201

# ✅ Créer nouvelle conversation
@app.route("/api/new_conversation", methods=["POST"])
def new_conversation():
    data = request.get_json()
    if not data or "user_id" not in data or "title" not in data:
        return jsonify({"error": "Champs manquants"}), 400

    new_conv = {
        "user_id": data["user_id"],
        "title": data["title"],
        "messages": [],
        "created_at": datetime.utcnow()
    }

    result = conversations_collection.insert_one(new_conv)
    return jsonify({"id": str(result.inserted_id), "title": new_conv["title"]})

# ✅ Sauvegarder une conversation
@app.route('/api/save_conversation', methods=['POST'])
def save_conversation():
    data = request.json
    user_id = data.get("user_id")
    title = data.get("title", "Sans titre")
    messages = data.get("messages", [])

    conv = {
        "user_id": user_id,
        "title": title,
        "messages": messages,
        "saved": True,
        "created_at": datetime.utcnow()
    }

    result = mongo.db.conversations.insert_one(conv)
    conv["_id"] = str(result.inserted_id)
    return jsonify(conv), 201

# ✅ Lister les conversations d’un user
@app.route("/api/conversations/<user_id>")
def get_conversations(user_id):
    convs = conversations_collection.find({"user_id": user_id}).sort("created_at", -1)
    return jsonify([
        {
            "id": str(c["_id"]),
            "title": c["title"],
            "created_at": c["created_at"].isoformat(),
            "messages": c.get("messages", [])  # ✅ inclure les messages ici
        }
        for c in convs
    ])


@app.route("/api/conversation_full/<conv_id>")
def get_full_conversation(conv_id):
    try:
        conv = conversations_collection.find_one({"_id": ObjectId(conv_id)})
    except (InvalidId, TypeError):
        return jsonify({"error": "ID invalide"}), 400

    if not conv:
        return jsonify({"error": "Conversation introuvable"}), 404

    return jsonify({
        "id": str(conv["_id"]),
        "title": conv["title"],
        "created_at": conv["created_at"].isoformat(),
        "messages": conv.get("messages", [])
    })
@app.route("/api/generate_report_pdf/<conv_id>")
def generate_report(conv_id):
    conv = conversations_collection.find_one({"_id": ObjectId(conv_id)})
    if not conv:
        return jsonify({"error": "Conversation non trouvée"}), 404

    title = conv.get("title", "Sans titre")
    created_at = conv.get("created_at", datetime.utcnow())

    # 🔄 Nouveau : lire les messages depuis la collection messages_collection
    msgs = messages_collection.find({"conversation_id": conv_id}).sort("timestamp", 1)

    messages = []
    for m in msgs:
        if m.get("user_message"):
            messages.append({"sender": "user", "text": m["user_message"]})
        if m.get("ai_response"):
            messages.append({"sender": "bot", "text": m["ai_response"]})

    # Nom fichier
    filename = f"rapport_{conv_id}.pdf"
    doc = SimpleDocTemplate(filename, pagesize=A4)

    # Styles
    styles = getSampleStyleSheet()
    user_style = ParagraphStyle(name="UserStyle", parent=styles["Normal"], fontSize=11, spaceAfter=10, textColor="#004080")
    ai_style = ParagraphStyle(name="AIStyle", parent=styles["Normal"], fontSize=11, spaceAfter=10, textColor="#008000")
    title_style = ParagraphStyle(name="Title", parent=styles["Title"], fontSize=16, spaceAfter=12, alignment=TA_LEFT)
    date_style = ParagraphStyle(name="Date", parent=styles["Normal"], fontSize=10, spaceAfter=20, textColor="#666666")

    # Contenu PDF
    content = []

    content.append(Paragraph(f"📄 Rapport - {title}", title_style))
    content.append(Paragraph(f"🕓 Date : {created_at.strftime('%Y-%m-%d %H:%M:%S')}", date_style))
    content.append(Paragraph("=" * 80, styles["Normal"]))
    content.append(Spacer(1, 0.5 * cm))

    if not messages:
        content.append(Paragraph("❌ Aucun message dans cette conversation.", styles["Normal"]))
    else:
        for msg in messages:
            sender = msg.get("sender")
            text = msg.get("text", "")
            if sender == "user":
                content.append(Paragraph("👤 Vous :", user_style))
            else:
                content.append(Paragraph("🤖 IA :", ai_style))
            content.append(Paragraph(text.replace("\n", "<br/>"), styles["Normal"]))
            content.append(Spacer(1, 0.4 * cm))

    # Générer fichier
    doc.build(content)
    return send_from_directory(".", filename, as_attachment=True)



# ✅ Obtenir les messages d’une conversation
@app.route("/api/messages/<conv_id>")
def get_messages(conv_id):
    msgs = messages_collection.find({"conversation_id": conv_id}).sort("timestamp", 1)
    result = []
    for m in msgs:
        if m["user_message"]:
            result.append({"sender": "user", "text": m["user_message"], "timestamp": m["timestamp"].isoformat()})
        if m["ai_response"]:
            result.append({"sender": "bot", "text": m["ai_response"], "timestamp": m["timestamp"].isoformat()})
    return jsonify(result)

# ✅ Supprimer une conversation
@app.route("/api/conversations/<conv_id>", methods=["DELETE"])
def delete_conversation(conv_id):
    messages_collection.delete_many({"conversation_id": conv_id})
    conversations_collection.delete_one({"_id": ObjectId(conv_id)})
    return jsonify({"message": "Conversation supprimée"})

# ✅ Analyse du code
@app.route("/api/analyser", methods=["POST"])
def analyser():
    try:
        data = request.get_json()
        if "user_id" not in data or "code" not in data:
            return jsonify({"error": "Champs manquants"}), 400

        prompt = PROMPTS.get(data.get("action", "analyse")) + data["code"]

        result = subprocess.run(
            ["ollama", "run", OLLAMA_MODEL],
            input=prompt,
            text=True,
            capture_output=True,
            timeout=180
        )

        response = result.stdout.strip()
        if not response:
            return jsonify({"error": "Aucune réponse générée"}), 500

        conv_id = data.get("conversation_id")
        if not conv_id:
            conv = conversations_collection.insert_one({
                "user_id": data["user_id"],
                "title": "Nouvelle conversation",
                "created_at": datetime.now(timezone.utc)
            })
            conv_id = conv.inserted_id

        messages_collection.insert_one({
            "conversation_id": str(conv_id),
            "user_message": data["code"],
            "ai_response": response,
            "timestamp": datetime.now(timezone.utc)
        })

        return jsonify({"result": response, "conversation_id": str(conv_id)})

    except Exception as e:
        traceback.print_exc()
        return jsonify({"error": f"Erreur serveur: {str(e)}"}), 500

if __name__ == "__main__":
    app.run(port=5050, debug=True)
