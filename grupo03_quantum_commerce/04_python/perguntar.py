"""Consulta local em linguagem natural. Usa dados simulados e não faz chamadas externas."""
import json
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from agent import Agent
from lab import Lab
from tools.contracts import ChatInput
from tools.http import QuantumAPI


def main():
    message = " ".join(sys.argv[1:]).strip() or input("Pergunta para o agente: ").strip()
    if not 0 < len(message) <= 1000:
        raise SystemExit("Informe uma pergunta de até 1.000 caracteres.")
    lab = Lab()
    api = QuantumAPI("https://lab.invalid", "grupo-03", transport=lab.transport())
    with TemporaryDirectory(prefix="grupo03-") as folder:
        agent = Agent(api, Path(folder))
        try:
            result = agent.chat(ChatInput(
                request_id=uuid4(), thread_id="aula06", message=message
            ))
            print("Simulação local com uma nova solicitação.")
            print(result["message"])
            print(json.dumps(result, ensure_ascii=False, indent=2))
        finally:
            agent.close()


if __name__ == "__main__":
    main()
