import unittest
from unittest.mock import patch

from fastapi.testclient import TestClient

from ai_chat_demo.app import create_app
from ai_chat_demo import app as app_module


class TestApiContracts(unittest.TestCase):
    def setUp(self):
        self.client = TestClient(create_app())

    def test_chat_accepts_question_and_history(self):
        with patch.object(app_module.pipe, "answer", return_value={
            "answer": "测试回答", "sources": []
        }):
            response = self.client.post("/api/chat", json={
                "question": "你好",
                "history": [{"role": "user", "content": "之前的问题"}]
            })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["answer"], "测试回答")

    def test_chat_rejects_missing_question(self):
        response = self.client.post("/api/chat", json={"message": "错误字段"})
        self.assertEqual(response.status_code, 422)

    def test_extract_accepts_json_body(self):
        valid_json = (
            '{"product":"显示器","quantity":2,'
            '"delivery_city":"上海","delivery_date":"2026-11-04"}'
        )
        with patch.object(app_module.llm, "chat_normal", return_value=valid_json):
            response = self.client.post("/api/extract", json={
                "input_text": "订购两台显示器，送到上海"
            })
        self.assertEqual(response.status_code, 200)
        self.assertIn("显示器", response.text)

    def test_delete_document_uses_post(self):
        with patch.object(app_module.rag_store, "delete_doc", return_value=2):
            response = self.client.post("/api/documents/delete/demo")
        self.assertEqual(response.status_code, 200)
        self.assertIn("删除成功", response.json()["message"])

    def test_upload_document_accepts_file(self):
        with patch.object(app_module.pipe, "ingest", return_value=1):
            response = self.client.post(
                "/api/documents/upload",
                files={"file": ("sample.txt", "测试知识库".encode("utf-8"), "text/plain")},
            )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertIn("导入成功", response.json()["message"])


if __name__ == "__main__":
    unittest.main()
