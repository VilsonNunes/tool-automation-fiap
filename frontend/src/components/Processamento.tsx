// Linha do tempo do processamento de uma resposta: verificação, chamadas ao LLM, ferramentas
// (com as regras aplicadas e os endpoints consultados), validação e resposta final.
import type { Chamada, Etapa, TipoEtapa } from '../types';

const ROTULO: Record<TipoEtapa, string> = {
  verificacao: 'Verificação',
  llm: 'LLM',
  ferramenta: 'Ferramenta',
  validacao: 'Validação',
  resposta: 'Resposta',
  erro: 'Erro',
};

const STATUS_LEGIVEL = { ok: 'ok', aviso: 'atenção', erro: 'erro' } as const;

function classeEndpoint(status: number | string): string {
  if (typeof status !== 'number') return status === 'cache' ? 'cor--neutra' : 'cor--erro';
  return status < 400 ? 'cor--ok' : 'cor--erro';
}

function argumentosLegiveis(args: Record<string, unknown>): string {
  return Object.entries(args)
    .map(([k, v]) => `${k}=${typeof v === 'string' ? `"${v}"` : JSON.stringify(v)}`)
    .join(', ');
}

function DetalheFerramenta({ chamada }: { chamada: Chamada }) {
  return (
    <div className="etapa__ferramenta">
      <p className="etapa__args">
        {chamada.nome}({argumentosLegiveis(chamada.argumentos)})
      </p>

      <p className="etapa__subtitulo">Regras aplicadas</p>
      {chamada.regras.length > 0 ? (
        <ul className="etapa__regras">
          {chamada.regras.map((r, i) => (
            <li key={i} className={r.ok ? 'cor--ok' : 'cor--erro'}>
              <span aria-hidden="true">{r.ok ? '✓' : '✗'}</span>
              <span className="sr-only">{r.ok ? 'aprovada: ' : 'recusada: '}</span>
              <span className="etapa__regra-nome">{r.nome}</span>
              {r.detalhe && <span className="etapa__regra-detalhe"> · {r.detalhe}</span>}
            </li>
          ))}
        </ul>
      ) : (
        <p className="etapa__vazio">nenhuma regra registrada com checar()</p>
      )}

      <p className="etapa__subtitulo">
        Endpoints consultados <span>· API Quantum Commerce /api/v1</span>
      </p>
      {chamada.endpoints.length > 0 ? (
        <ul className="etapa__endpoints">
          {chamada.endpoints.map((e, i) => (
            <li key={i} className="endpoint">
              <span className="endpoint__metodo">{e.metodo}</span>
              <span className="endpoint__rota">{e.rota}</span>
              <span className={`endpoint__status ${classeEndpoint(e.status)}`}>{e.status}</span>
            </li>
          ))}
        </ul>
      ) : (
        <p className="etapa__vazio">nenhuma chamada à API</p>
      )}
    </div>
  );
}

export function Processamento({ etapas }: { etapas: Etapa[] }) {
  if (etapas.length === 0) return null;
  const totalMs = etapas.reduce((soma, e) => soma + (e.ms ?? 0), 0);
  const rodadas = new Set(etapas.map((e) => e.passo).filter((p) => p !== null)).size;
  const ferramentas = etapas.filter((e) => e.tipo === 'ferramenta').length;

  return (
    <section className="processamento" aria-label="Processamento da resposta">
      <p className="processamento__titulo">
        Processamento{' '}
        <span>
          · {rodadas} rodada{rodadas === 1 ? '' : 's'} do LLM · {ferramentas} ferramenta{ferramentas === 1 ? '' : 's'}
          {totalMs > 0 && ` · ${totalMs} ms no backend`}
        </span>
      </p>
      <ol className="etapas">
        {etapas.map((e, i) => (
          <li key={i} className={`etapa etapa--${e.status} etapa--${e.tipo}`}>
            <span className="etapa__ponto" aria-hidden="true" />
            <div className="etapa__corpo">
              <p className="etapa__cabecalho">
                <span className="etapa__tipo">
                  {ROTULO[e.tipo]}
                  {e.passo !== null && ` · rodada ${e.passo}`}
                </span>
                <span className="etapa__titulo">{e.titulo}</span>
                <span className="sr-only"> ({STATUS_LEGIVEL[e.status]})</span>
                {e.ms !== null && <span className="etapa__ms">{e.ms} ms</span>}
              </p>
              {e.detalhe && <p className="etapa__detalhe">{e.detalhe}</p>}
              {e.ferramenta && <DetalheFerramenta chamada={e.ferramenta} />}
            </div>
          </li>
        ))}
      </ol>
    </section>
  );
}
