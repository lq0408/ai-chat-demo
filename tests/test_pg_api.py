import unittest
from unittest.mock import patch
from datetime import datetime, timezone

from fastapi.testclient import TestClient

from ai_chat_demo.app import create_app
from ai_chat_demo.pg_routes import get_current_user


DEMO_USER = {
    "user_id": 7,
    "username": "demo",
    "role": "user",
}


class TestPostgresApiRoutes(unittest.TestCase):
    def setUp(self):
        self.app = create_app()
        self.app.dependency_overrides[get_current_user] = lambda: DEMO_USER
        self.client = TestClient(self.app)

    def tearDown(self):
        self.app.dependency_overrides.clear()

    def test_create_session_uses_authenticated_user_id(self):
        session = {
            "session_id": 101,
            "user_id": DEMO_USER["user_id"],
            "title": "测试会话",
            "created_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
        }
        with (
            patch("ai_chat_demo.pg_routes.create_session", return_value=101) as create,
            patch("ai_chat_demo.pg_routes.get_session", return_value=session),
        ):
            response = self.client.post(
                "/api/v1/sessions",
                json={"title": "测试会话", "user_id": 999},
            )

        self.assertEqual(response.status_code, 200, response.text)
        create.assert_called_once_with(DEMO_USER["user_id"], "测试会话")
        self.assertEqual(response.json()["user_id"], DEMO_USER["user_id"])

    def test_list_sessions_returns_user_sessions(self):
        sessions = [{
            "session_id": 101,
            "user_id": DEMO_USER["user_id"],
            "title": "历史会话",
            "created_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
        }]
        with patch("ai_chat_demo.pg_routes.list_sessions", return_value=sessions) as list_fn:
            response = self.client.get("/api/v1/sessions")

        self.assertEqual(response.status_code, 200, response.text)
        list_fn.assert_called_once_with(DEMO_USER["user_id"])
        self.assertEqual(len(response.json()), 1)

    def test_rag_ask_persists_messages_once_on_backend(self):
        session = {
            "session_id": 101,
            "user_id": DEMO_USER["user_id"],
            "title": "测试会话",
            "created_at": datetime.now(timezone.utc),
            "updated_at": datetime.now(timezone.utc),
        }
        result = {
            "answer": "这是回答",
            "sources": [],
        }
        with (
            patch("ai_chat_demo.pg_routes.get_session", return_value=session),
            patch("ai_chat_demo.pg_routes.save_message") as save,
            patch("ai_chat_demo.pg_routes.rag_answer_pgvector", return_value=result) as answer,
        ):
            response = self.client.post(
                "/api/v1/rag/ask",
                json={
                    "question": "测试问题",
                    "session_id": 101,
                    "top_k": 5,
                },
            )

        self.assertEqual(response.status_code, 200, response.text)
        answer.assert_called_once_with("测试问题", 5, DEMO_USER["user_id"])
        self.assertEqual(save.call_count, 2)
        self.assertEqual(save.call_args_list[0].args, (101, "user", "测试问题"))
        self.assertEqual(save.call_args_list[1].args, (101, "assistant", "这是回答"))

    def test_rag_ask_rejects_session_owned_by_another_user(self):
        foreign_session = {
            "session_id": 202,
            "user_id": 999,
            "title": "其他用户的会话",
        }
        with (
            patch("ai_chat_demo.pg_routes.get_session", return_value=foreign_session),
            patch("ai_chat_demo.pg_routes.save_message") as save,
            patch("ai_chat_demo.pg_routes.rag_answer_pgvector") as answer,
        ):
            response = self.client.post(
                "/api/v1/rag/ask",
                json={"question": "不该读取", "session_id": 202, "top_k": 5},
            )

        self.assertEqual(response.status_code, 403)
        save.assert_not_called()
        answer.assert_not_called()


if __name__ == "__main__":
    unittest.main()
