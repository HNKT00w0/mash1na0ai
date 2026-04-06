import sys
import requests
import json
import os
from PyQt6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout, 
                             QHBoxLayout, QTextEdit, QLineEdit, QPushButton, 
                             QComboBox, QLabel, QSlider, QGroupBox, QRadioButton, QButtonGroup, QFrame)
from PyQt6.QtCore import Qt, QThread, pyqtSignal
from googletrans import Translator

# Повертаємо підтримку cgi для Python 3.14+
try:
    import cgi
except ImportError:
    import legacy_cgi as cgi

SAVE_FILE = "mashina_session.json"

class TranslationWorker(QThread):
    """Потік для перекладу запитів та відповідей"""
    translated = pyqtSignal(str)

    def __init__(self, text, dest_lang):
        super().__init__()
        self.text = text
        self.dest_lang = dest_lang
        self.translator = Translator()

    def run(self):
        try:
            if self.dest_lang == "original" or not self.text:
                self.translated.emit(self.text)
                return
            res = self.translator.translate(self.text, dest=self.dest_lang)
            self.translated.emit(res.text)
        except Exception:
            self.translated.emit(self.text) # Повертаємо оригінал при помилці

class ChatWorker(QThread):
    """Потік для зв'язку з OpenRouter"""
    finished = pyqtSignal(str)

    def __init__(self, api_key, model, messages, params):
        super().__init__()
        self.api_key = api_key
        self.model = model
        self.messages = messages
        self.params = params

    def run(self):
        try:
            headers = {
                "Authorization": f"Bearer {self.api_key}",
                "Content-Type": "application/json",
                "HTTP-Referer": "https://mashina-ai.local"
            }
            payload = {"model": self.model, "messages": self.messages, **self.params}
            r = requests.post("https://openrouter.ai/api/v1/chat/completions", 
                             headers=headers, json=payload, timeout=120)
            r.raise_for_status()
            data = r.json()
            ans = data['choices'][0]['message']['content'] if 'choices' in data else "Помилка API"
            self.finished.emit(ans)
        except Exception as e:
            self.finished.emit(f"Помилка зв'язку: {str(e)}")

class MashinaAI(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("Mashina AI - Pro Edition")
        self.resize(1200, 800)
        
        self.api_key = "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"
        self.history = []
        self.all_models = []
        self.current_lang = "uk"

        self.init_ui()
        self.load_session()
        self.fetch_catalog()

    def init_ui(self):
        main_widget = QWidget()
        self.setCentralWidget(main_widget)
        main_layout = QHBoxLayout(main_widget)

        # --- ЧАТ (ЛІВА ПАНЕЛЬ) ---
        chat_container = QVBoxLayout()
        self.chat_display = QTextEdit()
        self.chat_display.setReadOnly(True)
        self.chat_display.setStyleSheet("""
            background-color: #050505; color: #00d4ff; 
            font-family: 'Consolas', monospace; font-size: 13px; 
            border: 1px solid #1a1a1a; padding: 10px;
        """)
        chat_container.addWidget(self.chat_display)

        self.input_field = QLineEdit()
        self.input_field.setPlaceholderText("Напишіть запит будь-якою мовою...")
        self.input_field.setStyleSheet("background-color: #111; color: white; padding: 10px; border: 1px solid #333;")
        self.input_field.returnPressed.connect(self.send_message)
        chat_container.addWidget(self.input_field)
        main_layout.addLayout(chat_container, 3)

        # --- САЙДБАР (ПРАВА ПАНЕЛЬ) ---
        sidebar = QVBoxLayout()
        
        # Вибір мови
        lang_group = QGroupBox("Мова інтерфейсу AI")
        lang_group.setStyleSheet("color: #00ffcc;")
        l_layout = QVBoxLayout(lang_group)
        self.lang_buttons = QButtonGroup()
        for name, code in [("Українська", "uk"), ("English", "en"), ("Русский", "ru"), ("Оригінал", "original")]:
            rb = QRadioButton(name)
            if code == self.current_lang: rb.setChecked(True)
            rb.toggled.connect(lambda checked, c=code: setattr(self, 'current_lang', c) if checked else None)
            self.lang_buttons.addButton(rb)
            l_layout.addWidget(rb)
        sidebar.addWidget(lang_group)

        # Моделі та пошук
        model_group = QGroupBox("Каталог OpenRouter")
        m_layout = QVBoxLayout(model_group)
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("🔍 Пошук моделі...")
        self.search_input.textChanged.connect(self.filter_models)
        m_layout.addWidget(self.search_input)
        self.model_selector = QComboBox()
        m_layout.addWidget(self.model_selector)
        sidebar.addWidget(model_group)

        # Слайдери параметрів
        self.temp_label = QLabel("Креативність: 0.7")
        sidebar.addWidget(self.temp_label)
        self.temp_slider = QSlider(Qt.Orientation.Horizontal)
        self.temp_slider.setRange(0, 20); self.temp_slider.setValue(7)
        self.temp_slider.valueChanged.connect(lambda v: self.temp_label.setText(f"Креативність: {v/10}"))
        sidebar.addWidget(self.temp_slider)

        self.token_label = QLabel("Довжина: 1000")
        sidebar.addWidget(self.token_label)
        self.token_slider = QSlider(Qt.Orientation.Horizontal)
        self.token_slider.setRange(128, 4000); self.token_slider.setValue(1000)
        self.token_slider.valueChanged.connect(lambda v: self.token_label.setText(f"Довжина: {v}"))
        sidebar.addWidget(self.token_slider)

        sidebar.addStretch()
        
        reset_btn = QPushButton("ОЧИСТИТИ ВСЕ")
        reset_btn.setStyleSheet("background-color: #440000; color: white;")
        reset_btn.clicked.connect(self.reset_session)
        sidebar.addWidget(reset_btn)

        main_layout.addLayout(sidebar, 1)

    def fetch_catalog(self):
        try:
            res = requests.get("https://openrouter.ai/api/v1/models", timeout=10)
            self.all_models = sorted([m['id'] for m in res.json()['data']])
            self.filter_models()
        except:
            self.model_selector.addItem("google/gemma-4-31b-it")

    def filter_models(self):
        query = self.search_input.text().lower()
        self.model_selector.clear()
        self.model_selector.addItems([m for m in self.all_models if query in m.lower()])

    def send_message(self):
        text = self.input_field.text().strip()
        if not text: return
        self.chat_display.append(f"<b style='color:#ffffff;'>Ви:</b> {text}")
        self.input_field.clear()

        # Крок 1: Переклад на англійську для ШІ
        self.trans_in = TranslationWorker(text, "en")
        self.trans_in.translated.connect(self.request_ai)
        self.trans_in.start()

    def request_ai(self, english_text):
        self.history.append({"role": "user", "content": english_text})
        params = {"temperature": self.temp_slider.value()/10, "max_tokens": self.token_slider.value()}
        
        self.ai_worker = ChatWorker(self.api_key, self.model_selector.currentText(), self.history, params)
        self.ai_worker.finished.connect(self.translate_response)
        self.ai_worker.start()

    def translate_response(self, ai_text):
        # Крок 2: Переклад відповіді на цільову мову
        self.trans_out = TranslationWorker(ai_text, self.current_lang)
        self.trans_out.translated.connect(self.finish_chat)
        self.trans_out.start()

    def finish_chat(self, final_text):
        self.chat_display.append(f"<b style='color:#00ff88;'>AI ({self.current_lang}):</b> {final_text}\n")
        self.history.append({"role": "assistant", "content": final_text})
        self.save_session()

    def save_session(self):
        data = {"lang": self.current_lang, "history": self.history, "model": self.model_selector.currentText()}
        with open(SAVE_FILE, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=4)

    def load_session(self):
        if os.path.exists(SAVE_FILE):
            try:
                with open(SAVE_FILE, "r", encoding="utf-8") as f:
                    data = json.load(f)
                    self.current_lang = data.get("lang", "uk")
                    self.history = data.get("history", [])
                    for msg in self.history:
                        role = "Ви" if msg['role'] == 'user' else "AI"
                        self.chat_display.append(f"<b>{role}:</b> {msg['content']}\n")
            except: pass

    def reset_session(self):
        if os.path.exists(SAVE_FILE): os.remove(SAVE_FILE)
        self.history = []; self.chat_display.clear()

if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = MashinaAI()
    window.show()
    sys.exit(app.exec())