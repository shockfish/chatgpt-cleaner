import time
from datetime import datetime

import inquirer
from playwright.sync_api import sync_playwright

BASE_URL = "https://chatgpt.com"
PROFILE_DIR = "./chatgpt_browser_profile"
PAGE_SIZE = 100


def get_token(page):
    return page.evaluate("""
        async () => {
            const response = await fetch('/api/auth/session');
            const data = await response.json();
            return data.accessToken || null;
        }
    """)


def api(page, token, path, method="GET", body=None):
    return page.evaluate("""
        async ({token, path, method, body}) => {
            const response = await fetch(path, {
                method,
                credentials: 'include',
                headers: {
                    'Authorization': `Bearer ${token}`,
                    'Content-Type': 'application/json'
                },
                body: body ? JSON.stringify(body) : undefined
            });

            if (!response.ok) {
                throw new Error(`HTTP ${response.status}`);
            }

            return await response.json();
        }
    """, {
        "token": token,
        "path": path,
        "method": method,
        "body": body
    })


def get_chats(page, token):
    chats = {}

    for archived in (False, True):
        offset = 0

        while True:
            path = (
                "/backend-api/conversations"
                f"?offset={offset}"
                f"&limit={PAGE_SIZE}"
                "&order=updated"
                f"&is_archived={str(archived).lower()}"
            )

            data = api(page, token, path)
            items = data.get("items", [])

            if not items:
                break

            for chat in items:
                chats[chat["id"]] = chat

            offset += len(items)

            print(
                f"\rЗагружено чатов: {len(chats)}",
                end="",
                flush=True
            )

            total = data.get("total")

            if total is not None and offset >= total:
                break

            time.sleep(0.3)

    print()

    return sorted(
        chats.values(),
        key=lambda chat: chat.get("update_time") or "",
        reverse=True
    )


def chat_label(chat):
    title = chat.get("title") or "Без названия"
    title = " ".join(title.split())

    raw_date = chat.get("update_time") or ""

    try:
        date = datetime.fromisoformat(
            raw_date.replace("Z", "+00:00")
        ).strftime("%Y-%m-%d")
    except ValueError:
        date = "----------"

    archived = "[Архив] " if chat.get("is_archived") else ""

    return f"{date} | {archived}{title}"


def select_chats(chats):
    choices = [
        (chat_label(chat), chat["id"])
        for chat in chats
    ]

    answers = inquirer.prompt([
        inquirer.Checkbox(
            "selected",
            message="Выберите чаты для удаления",
            choices=choices,
            carousel=True
        )
    ])

    return answers["selected"] if answers else []


def delete_chat(page, token, chat_id):
    return api(
        page,
        token,
        f"/backend-api/conversation/{chat_id}",
        method="PATCH",
        body={"is_visible": False}
    )


def main():
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch_persistent_context(
            PROFILE_DIR,
            headless=False
        )

        try:
            page = browser.pages[0] if browser.pages else browser.new_page()
            page.goto(BASE_URL, wait_until="domcontentloaded")

            token = get_token(page)

            if not token:
                print("Войдите в ChatGPT в открывшемся браузере.")
                input("После авторизации нажмите Enter... ")
                token = get_token(page)

            if not token:
                print("Не удалось авторизоваться.")
                return

            print("Загружаю список чатов...")
            chats = get_chats(page, token)

            if not chats:
                print("Чаты не найдены.")
                return

            selected = select_chats(chats)

            if not selected:
                print("Ничего не выбрано.")
                return

            chat_map = {
                chat["id"]: chat for chat in chats
            }

            print(f"\nВыбрано чатов: {len(selected)}\n")

            for chat_id in selected:
                print(f"  - {chat_label(chat_map[chat_id])}")

            confirmation = inquirer.prompt([
                inquirer.Confirm(
                    "delete",
                    message=f"Удалить {len(selected)} чатов навсегда?",
                    default=False
                )
            ])

            if not confirmation or not confirmation["delete"]:
                print("Удаление отменено.")
                return

            deleted = 0
            failed = 0

            for index, chat_id in enumerate(selected, 1):
                title = chat_map[chat_id].get("title")

                try:
                    delete_chat(page, token, chat_id)
                    deleted += 1
                    print(f"[{index}/{len(selected)}] ✓ {title}")

                except Exception as error:
                    failed += 1
                    print(f"[{index}/{len(selected)}] ✗ {title}: {error}")

                time.sleep(0.5)

            print(f"\nУдалено: {deleted}")
            print(f"Ошибок: {failed}")

        finally:
            browser.close()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\nОперация прервана.")
