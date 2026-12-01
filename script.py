import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime

from playwright.sync_api import sync_playwright
from prompt_toolkit.application import Application
from prompt_toolkit.key_binding import KeyBindings
from prompt_toolkit.layout import HSplit, VSplit, Layout, Window
from prompt_toolkit.layout.controls import FormattedTextControl
from prompt_toolkit.widgets import TextArea

BASE_URL = "https://chatgpt.com"
PAGE_SIZE = 100


class BrowserSession:
    def __init__(self):
        self.executor = ThreadPoolExecutor(max_workers=1)

    def start(self):
        self.playwright = sync_playwright().start()
        try:
            self.browser = self.playwright.chromium.launch_persistent_context("./chatgpt_browser_profile", headless=False)
            self.page = self.browser.pages[0] if self.browser.pages else self.browser.new_page()
            self.page.goto(BASE_URL, wait_until="domcontentloaded")
        except BaseException:
            if hasattr(self, "browser"):
                self.browser.close()
            self.playwright.stop()
            raise

    def close(self):
        try:
            self.browser.close()
        finally:
            self.playwright.stop()

    def token(self):
        return self.page.evaluate("""async () => {
            const response = await fetch('/api/auth/session');
            const data = await response.json();
            return data.accessToken || null;
        }""")

    def request(self, path, method="GET", body=None):
        result = self.page.evaluate("""async ({path, method, body}) => {
            const auth = await fetch('/api/auth/session', {credentials: 'include'}).then(r => r.json());
            if (!auth.accessToken) return {error: 'Сессия истекла, войдите снова в браузере.'};
            const response = await fetch(path, {method, credentials: 'include',
                headers: {'Authorization': `Bearer ${auth.accessToken}`, 'Content-Type': 'application/json'},
                body: body == null ? undefined : JSON.stringify(body)});
            if (!response.ok) return {error: `HTTP ${response.status}`};
            return {data: await response.json()};
        }""", {"path": path, "method": method, "body": body})
        if result.get("error"):
            raise RuntimeError(result["error"])
        return result["data"]


def api(session, path, method="GET", body=None):
    return session.executor.submit(session.request, path, method, body).result()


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
    search = TextArea(height=1, prompt="Поиск: ", multiline=False)
    preview = TextArea(text="", read_only=True, scrollbar=True, wrap_lines=True)
    bindings = KeyBindings()

    def load_preview():
        visible = state["visible"]
        if not visible:
            state["requested"] = None
            preview.text = "Чаты не найдены."
            return
        chat = visible[state["index"]]
        chat_id = chat["id"]
        state["requested"] = chat_id
        if chat_id in cache:
            preview.text = cache[chat_id]
            return
        preview.text = "Загрузка предпросмотра..."
        future = session.executor.submit(session.request, f"/backend-api/conversation/{chat_id}")

        def complete(result):
            try:
                text = format_preview(result.result())
            except Exception as error:
                text = f"Не удалось загрузить предпросмотр: {error}"
            def show():
                cache[chat_id] = text
                if state["requested"] == chat_id:
                    preview.text = text
                    app.invalidate()
            try:
                app.loop.call_soon_threadsafe(show)
            except RuntimeError:
                pass
        future.add_done_callback(complete)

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
    return app.run()


def main():
    session = BrowserSession()
    started = False
    try:
        session.executor.submit(session.start).result()
        started = True
        if not session.executor.submit(session.token).result():
            print("Войдите в ChatGPT в открывшемся браузере.")
            input("После авторизации нажмите Enter... ")
            if not session.executor.submit(session.token).result():
                print("Не удалось авторизоваться.")
                return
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

    finally:
        if started:
            session.executor.submit(session.close).result()
        session.executor.shutdown(wait=True)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nОперация прервана.")
    except (RuntimeError, OSError) as error:
        print(f"Ошибка: {error}")
