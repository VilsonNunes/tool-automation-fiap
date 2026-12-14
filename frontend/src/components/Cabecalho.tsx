import { useState } from 'react';

interface Props {
  online: boolean | null;
  onNovaConversa: () => void;
}

function Marca() {
  const [semLogo, setSemLogo] = useState(false);
  if (semLogo) {
    return (
      <span className="marca-texto" aria-label="FIAP">
        FIAP
      </span>
    );
  }
  return <img className="marca-logo" src="/fiap-logo.svg" alt="FIAP" onError={() => setSemLogo(true)} />;
}

function StatusBackend({ online }: { online: boolean | null }) {
  const estado = online === null ? 'verificando' : online ? 'online' : 'offline';
  return (
    <span className={`status status--${estado}`} title="Status do backend (/health a cada 15 s)">
      <span className="status__ponto" aria-hidden="true" />
      <span className="sr-only">Backend </span>
      {estado}
    </span>
  );
}

export function Cabecalho({ online, onNovaConversa }: Props) {
  return (
    <header className="cabecalho">
      <div className="cabecalho__marca">
        <Marca />
        <span className="cabecalho__sep" aria-hidden="true" />
        <span className="eyebrow cabecalho__curso">MBA · AI AGENTS, KNOWLEDGE MANAGEMENT AND PROMPT ENGINEERING</span>
      </div>
      <div className="cabecalho__acoes">
        <span className="cabecalho__produto">Quantum Knowledge Agent · v1</span>
        <StatusBackend online={online} />
        <button type="button" className="btn btn--secundario" onClick={onNovaConversa}>
          Nova conversa
        </button>
      </div>
    </header>
  );
}
