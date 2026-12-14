import { lerEtapas } from '../api/chat';
import { Processamento } from './Processamento';

export interface Inspecao {
  bruto: unknown;
  latenciaMs: number | null;
  status: number | null; // status HTTP; null quando não houve resposta
}

interface Props {
  aberto: boolean;
  onAlternar: () => void;
  inspecao: Inspecao | null;
}

export function Inspecionar({ aberto, onAlternar, inspecao }: Props) {
  return (
    <section className="inspecionar">
      <button
        type="button"
        className="btn btn--link"
        aria-expanded={aberto}
        aria-controls="painel-inspecionar"
        onClick={onAlternar}
      >
        {aberto ? 'Fechar inspeção' : 'Inspecionar'}
      </button>
      {aberto && (
        <div id="painel-inspecionar" className="inspecionar__painel">
          {inspecao ? (
            <>
              <p className="inspecionar__meta">
                <span>
                  Tempo de resposta: <strong>{inspecao.latenciaMs !== null ? `${inspecao.latenciaMs} ms` : '–'}</strong>
                </span>
                <span>
                  HTTP: <strong>{inspecao.status ?? 'sem resposta'}</strong>
                </span>
              </p>
              <Processamento
                etapas={
                  typeof inspecao.bruto === 'object' && inspecao.bruto !== null
                    ? lerEtapas((inspecao.bruto as Record<string, unknown>).etapas)
                    : []
                }
              />
              <pre className="inspecionar__json" tabIndex={0} aria-label="JSON bruto da última resposta">
                {typeof inspecao.bruto === 'string' ? inspecao.bruto : JSON.stringify(inspecao.bruto, null, 2)}
              </pre>
            </>
          ) : (
            <p className="inspecionar__meta">Nenhuma resposta ainda. Envie uma mensagem.</p>
          )}
        </div>
      )}
    </section>
  );
}
