# 🤖 A.R.I.F. AI
### Adaptive Real-time Intelligent Friend

A.R.I.F. AI is an intelligent personal assistant designed to provide a smart and interactive user experience through AI-powered conversations, personal memory, voice interaction, and system automation.

## 🌐 Live Demo

**Try A.R.I.F. AI:** https://arif-ai-qhni.onrender.com

## ✨ Features

- **AI-Powered Chat:** Interact with an AI assistant using Gemini.
- **Personal Memory:** Store and retrieve personal information.
- **Chat History:** Access previous conversations.
- **Multilingual Interaction:** Supports English, Telugu, and Roman Telugu.
- **Voice Interaction:** Voice input and text-to-speech capabilities.
- **System Automation:** Perform supported tasks on the local computer.
- **Image Studio:** Generate images using an external image-generation service.
- **Blue Nebula UI:** Modern and interactive user interface.
- **Database Integration:** PostgreSQL support for cloud deployment.

## 🛠️ Technologies Used

### Backend
- Python
- Django

### Frontend
- HTML
- CSS
- JavaScript

### AI Integration
- Google Gemini API
- Ollama

### Database
- SQLite
- PostgreSQL

### Deployment
- GitHub
- Render
- Neon PostgreSQL

## 🚀 Run Locally

### 1. Clone the repository

```bash
git clone https://github.com/arif-yaparalapalle/ARIF-AI.git
```

### 2. Navigate to the project

```bash
cd ARIF-AI
```

### 3. Create a virtual environment

```bash
python -m venv venv
```

### 4. Activate the environment

Windows:

```bash
venv\Scripts\activate
```

### 5. Install dependencies

```bash
pip install -r requirements.txt
```

### 6. Configure environment variables

Create a `.env` file and configure the required settings:

```env
DJANGO_SECRET_KEY=your-secret-key
DJANGO_DEBUG=True
AI_PROVIDER=gemini
GEMINI_API_KEY=your-gemini-api-key
GEMINI_MODEL=gemini-3.5-flash-lite
```

Configure your database connection if using PostgreSQL.

### 7. Run migrations

```bash
python backend/manage.py migrate
```

### 8. Start the development server

```bash
python backend/manage.py runserver
```

Open your browser:

`http://127.0.0.1:8000/`

## 📂 Project Structure

```text
ARIF-AI/
│
├── backend/
│   ├── config/
│   ├── core/
│   └── manage.py
│
├── requirements.txt
├── .gitignore
└── README.md
```

## 👨‍💻 Developer

**Arif Yaparalapalle**

- GitHub: https://github.com/arif-yaparalapalle
- LinkedIn: https://linkedin.com/in/arif-yaparalapalle-71359740b/
- Portfolio: https://arif-yaparalapalle.github.io/my-portfolio/

## 🎯 Project Goal

The goal of A.R.I.F. AI is to build a personal intelligent assistant that combines AI conversations, memory, voice interaction, and automation into one platform.

---

**Built with ❤️ using Python and Django.**