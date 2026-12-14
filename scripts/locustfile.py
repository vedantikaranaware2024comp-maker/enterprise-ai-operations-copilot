"""Locust load-testing script for the Enterprise AI Operations Copilot Streamlit server."""

from __future__ import annotations

from locust import HttpUser, between, task


class CopilotUser(HttpUser):
    wait_time = between(0.5, 1.5)

    @task(3)
    def load_home(self) -> None:
        self.client.get("/")

    @task(1)
    def health_check(self) -> None:
        self.client.get("/_stcore/health")
