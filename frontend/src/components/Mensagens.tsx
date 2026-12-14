import { useEffect, useRef } from 'react';
import type { Chamada, ChatResponse, Fonte } from '../types';

export type Mensagem =
  | { id: string; papel: 'usuario'; texto: string }
  | { id: string; papel: 'agente'; resposta: ChatResponse }
  | { id: string; papel: 'erro'; texto: string; detalhe?: string };

const formatoScore = new Intl.NumberFormat('pt-BR', { minimumFractionDigits: 2, maximumFractionDigits: 2 });

function ChipFonte({ fonte }: { fonte: Fonte }) {
  const score = Number.isFinite(fonte.score) ? formatoScore.format(fonte.score) : '–';
  return (
    <li className="fonte">
      <span className="fonte__doc">{fonte.doc}</span> · {fonte.secao} · {score}
    </li>
  );
}

function ChipFerramenta({ chamada }: { chamada: Chamada }) {
  const args = Object.values(chamada.argumentos).map(String).join(', ');
  return (
    <li className={`ferramenta${chamada.ok ? '' : ' ferramenta--erro'}`} title={JSON.stringify(chamada.argumentos)}>
      <span className="ferramenta__nome">{chamada.nome}</span>({args.length > 48 ? `${args.slice(0, 48)}…` : args})
      {!chamada.ok && <span className="sr-only"> (erro)</span>}
    </li>
  );
}

function MensagemAgente({ resposta }: { resposta: ChatResponse }) {
  return (
    <article className="msg msg--agente">
      <span className="sr-only">Agente: </span>
      <p className="eyebrow msg__intent">{resposta.intent}</p>
      {resposta.ferramentas.length > 0 && (
        <ul className="ferramentas" aria-label="Ferramentas usadas">
          {resposta.ferramentas.map((c, i) => (
            <ChipFerramenta key={`${c.nome}-${i}`} chamada={c} />
          ))}
        </ul>
      )}
      <div className="msg__texto">{resposta.answer}</div>
      {resposta.sources.length > 0 && (
        <ul className="fontes" aria-label="Fontes">
          {resposta.sources.map((f, i) => (
            <ChipFonte key={`${f.doc}-${f.secao}-${i}`} fonte={f} />
          ))}
        </ul>
      )}
      {resposta.needs_human && (
        <div className="faixa faixa--aviso" role="note">
          Este caso precisa de revisão humana. Nenhum atendente foi acionado automaticamente.
        </div>
      )}
    </article>
  );
}

function Digitando() {
  return (
    <div className="msg msg--agente msg--digitando">
      <span className="sr-only">O agente está digitando</span>
      <span className="digitando" aria-hidden="true">
        <span />
        <span />
        <span />
      </span>
    </div>
  );
}

interface Props {
  mensagens: Mensagem[];
  digitando: boolean;
  rolar?: boolean;
}

export function Mensagens({ mensagens, digitando, rolar = true }: Props) {
  const fimRef = useRef<HTMLDivElement>(null);

  useEffect(() => {
    if (!rolar) return;
    const reduzir = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    fimRef.current?.scrollIntoView({ behavior: reduzir ? 'auto' : 'smooth', block: 'end' });
  }, [mensagens, digitando, rolar]);

  return (
    <div className="mensagens" role="log" aria-live="polite" aria-relevant="additions" aria-label="Conversa">
      {mensagens.map((m) => {
        if (m.papel === 'usuario') {
          return (
            <article key={m.id} className="msg msg--usuario">
              <span className="sr-only">Você: </span>
              <div className="msg__texto">{m.texto}</div>
            </article>
          );
        }
        if (m.papel === 'agente') return <MensagemAgente key={m.id} resposta={m.resposta} />;
        return (
          <div key={m.id} className="faixa faixa--erro" role="alert">
            <p>{m.texto}</p>
            {m.detalhe && <pre className="faixa__detalhe">{m.detalhe}</pre>}
          </div>
        );
      })}
      {digitando && <Digitando />}
      <div ref={fimRef} />
    </div>
  );
}
