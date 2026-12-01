import json
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from getpass import getpass
from threading import Lock

import requests
from prompt_toolkit.application import Application
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import HSplit, VSplit, Layout, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.widgets import TextArea

BASE_URL = "https://chatgpt.com"
PAGE_SIZE = 100


def get_token():
    print("Войдите в ChatGPT в браузере по умолчанию. Затем откройте страницу сессии,")
    print("скопируйте её содержимое целиком и вставьте ниже (ввод скрыт).")
    webbrowser.open(f"{BASE_URL}/api/auth/session")
    value = getpass("Содержимое страницы сессии или accessToken: ").strip()
    try:
        value = json.loads(value).get("accessToken", "")
    except (ValueError, AttributeError):
        pass
    return value


def api(session, path, method="GET", body=None):
    response = session.request(method, BASE_URL + path, json=body, timeout=30)
    response.raise_for_status()
    return response.json()


def get_chats(session):
    chats = {}
    for archived in (False, True):
        offset = 0
        while True:
            path = (f"/backend-api/conversations?offset={offset}&limit={PAGE_SIZE}"
                    f"&order=updated&is_archived={str(archived).lower()}")
            data = api(session, path)
            items = data.get("items", [])
            if not items:
                break
            for chat in items:
                chats[chat["id"]] = chat
            offset += len(items)
            print(f"\rЗагружено чатов: {len(chats)}", end="", flush=True)
            if data.get("total") is not None and offset >= data["total"]:
                break
            time.sleep(0.3)
    print()
    return sorted(chats.values(), key=lambda chat: chat.get("update_time") or "", reverse=True)


def chat_label(chat):
    title = " ".join((chat.get("title") or "Без названия").split())
    try:
        date = datetime.fromisoformat((chat.get("update_time") or "").replace("Z", "+00:00")).strftime("%Y-%m-%d")
    except ValueError:
        date = "----------"
    return f"{date} | {'[Архив] ' if chat.get('is_archived') else ''}{title}"


def format_preview(data):
    mapping = data.get("mapping") or {}
    # Follow the active branch so regenerated responses are not duplicated.
    chain, seen = [], set()
    node_id = data.get("current_node")
    while node_id and node_id in mapping and node_id not in seen:
        seen.add(node_id)
        node = mapping[node_id]
        chain.append(node)
        node_id = node.get("parent")
    nodes = reversed(chain) if chain else mapping.values()
    messages = []
    for node in nodes:
        message = node.get("message") or {}
        role = (message.get("author") or {}).get("role")
        if role not in ("user", "assistant"):
            continue
        content = message.get("content") or {}
        parts = content.get("parts") or []
        text = "\n".join(part for part in parts if isinstance(part, str)).strip()
        if text:
            messages.append(f"{'Вы' if role == 'user' else 'ChatGPT'}:\n{text}")
    return "\n\n".join(messages) or "В этом чате нет текстовых сообщений для предпросмотра."


def select_chats(chats, session):
    selected, cache = set(), {}
    state = {"index": 0, "visible": chats, "requested": None}
    lock = Lock()
    executor = ThreadPoolExecutor(max_workers=1)
    search = TextArea(height=1, prompt="Поиск: ", multiline=False)
    preview = TextArea(text="", read_only=True, scrollbar=True, wrap_lines=True)
    bindings = KeyBindings()

    def load_preview():
        visible = state["visible"]
        if not visible:
            preview.text = "Чаты не найдены."
            return
        chat = visible[state["index"]]
        chat_id = chat["id"]
        state["requested"] = chat_id
        if chat_id in cache:
            preview.text = cache[chat_id]
            return
        preview.text = "Загрузка предпросмотра..."
        def fetch():
            try:
                # A separate session avoids sharing mutable requests state across threads.
                with requests.Session() as worker:
                    worker.headers.update(session.headers)
                    result = format_preview(api(worker, f"/backend-api/conversation/{chat_id}"))
            except Exception as error:
                result = f"Не удалось загрузить предпросмотр: {error}"
            with lock:
                cache[chat_id] = result
            if state["requested"] == chat_id:
                app.loop.call_soon_threadsafe(show_preview, chat_id)
        executor.submit(fetch)

    def show_preview(chat_id):
        if state["requested"] == chat_id:
            preview.text = cache[chat_id]
            app.invalidate()

    def filter_chats(_):
        query = search.text.casefold().split()
        state["visible"] = [c for c in chats if all(word in chat_label(c).casefold() for word in query)]
        state["index"] = 0
        load_preview()

    search.buffer.on_text_changed += filter_chats

    def list_text():
        lines = []
        for index, chat in enumerate(state["visible"]):
            marker = "●" if chat["id"] in selected else "○"
            style = "reverse" if index == state["index"] else ""
            lines.append((style, f" {marker} {chat_label(chat)} "))
            lines.append(("", "\n"))
        return lines or [("", "  Нет совпадений")]

    listing = Window(FormattedTextControl(list_text, focusable=False), wrap_lines=False, always_hide_cursor=True)
    @bindings.add("up")
    @bindings.add("down")
    def move(event):
        if state["visible"]:
            delta = -1 if event.key_sequence[0].key == "up" else 1
            state["index"] = (state["index"] + delta) % len(state["visible"])
            # Keep the highlighted row in view.
            listing.vertical_scroll = max(0, state["index"] - max(1, listing.render_info.window_height if listing.render_info else 10) + 1)
            load_preview()

    @bindings.add("c-space")
    def toggle(event):
        if state["visible"]:
            chat_id = state["visible"][state["index"]]["id"]
            if chat_id in selected:
                selected.remove(chat_id)
            else:
                selected.add(chat_id)

    @bindings.add("enter")
    def accept(event):
        event.app.exit(result=[c["id"] for c in chats if c["id"] in selected])

    @bindings.add("c-c")
    @bindings.add("escape")
    def cancel(event):
        event.app.exit(result=[])

    @bindings.add("pageup")
    @bindings.add("pagedown")
    def scroll(event):
        amount = max(1, (preview.window.render_info.window_height if preview.window.render_info else 10) - 1)
        if event.key_sequence[0].key == "pageup":
            amount = -amount
        preview.window.vertical_scroll = max(0, preview.window.vertical_scroll + amount)

    root = HSplit([search, VSplit([listing, Window(width=1, char="│"), preview]),
                   Window(FormattedTextControl("↑/↓ выбор  Ctrl+Space отметить  PgUp/PgDn просмотр  Enter продолжить  Esc отмена"), height=1)])
    app = Application(layout=Layout(root, focused_element=search), key_bindings=bindings, full_screen=True)
    # The event loop is available only after the application starts.
    app.pre_run_callables.append(load_preview)
    try:
        return app.run()
    finally:
        executor.shutdown(wait=True, cancel_futures=True)


def main():
    token = get_token()
    if not token:
        print("Не удалось получить токен авторизации.")
        return
    with requests.Session() as session:
        session.headers.update({"Authorization": f"Bearer {token}", "Content-Type": "application/json"})
        print("Загружаю список чатов...")
        chats = get_chats(session)
        if not chats:
            print("Чаты не найдены.")
            return
        selected = select_chats(chats, session)
        if not selected:
            print("Ничего не выбрано.")
            return
        chat_map = {chat["id"]: chat for chat in chats}
        print(f"\nВыбрано чатов: {len(selected)}\n")
        for chat_id in selected:
            print(f"  - {chat_label(chat_map[chat_id])}")
        if input("Удалить выбранные чаты? Введите DELETE для подтверждения: ").strip() != "DELETE":
            print("Удаление отменено.")
            return
        deleted = failed = 0
        for index, chat_id in enumerate(selected, 1):
            try:
                api(session, f"/backend-api/conversation/{chat_id}", "PATCH", {"is_visible": False})
                deleted += 1
                print(f"[{index}/{len(selected)}] ✓ {chat_map[chat_id].get('title')}")
            except Exception as error:
                failed += 1
                print(f"[{index}/{len(selected)}] ✗ {chat_map[chat_id].get('title')}: {error}")
            time.sleep(0.5)
        print(f"\nУдалено: {deleted}\nОшибок: {failed}")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nОперация прервана.")
    except requests.RequestException as error:
        print(f"Ошибка запроса: {error}")
