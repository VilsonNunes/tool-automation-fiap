import json
from pathlib import Path
from tempfile import TemporaryDirectory
from uuid import uuid4

from agent import Agent
from lab import Lab
from tools.contracts import ChatInput, DecisionInput
from tools.http import QuantumAPI


def main():
    lab = Lab()
    with TemporaryDirectory(prefix="quantum-commerce-", dir=".") as data:
        agent = Agent(QuantumAPI("https://lab.example", "grupo-03", transport=lab.transport()),
                      Path(data), interactions=True)
        try:
            for percent in (8, 15, 30):
                entry = ChatInput(request_id=uuid4(), thread_id="demo",
                                  message=f"Envio SHP-90045. Quero cupom de {percent}%.")
                result = agent.chat(entry)
                print(json.dumps(result, ensure_ascii=False))
                if percent == 30:
                    result = agent.decide(str(entry.request_id), DecisionInput(
                        approval_id=result["approval_id"], decision="approved",
                        comment="Atraso e valor conferidos.",
                    ), "demo-logistica", "logistica")
                    print(json.dumps(result, ensure_ascii=False))
        finally:
            agent.close()


if __name__ == "__main__":
    main()
