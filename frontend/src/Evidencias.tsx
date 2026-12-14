import { useRef, useState } from 'react';
import { toPng } from 'html-to-image';
import { Mensagens } from './components/Mensagens';
import type { ChatResponse } from './types';
import registros from './amostra.json';

const rotulos = ['Política de devolução', 'Consulta de pedido', 'Cupom de 8% emitido', 'Emissão automática de 30% recusada'];
type Caso = ChatResponse & { pergunta: string; latencia_ms: number; linha: number };

export default function Evidencias() {
  const painel = useRef<HTMLDivElement>(null);
  const [aviso, setAviso] = useState('');
  async function exportar() {
    if (!painel.current) return;
    try {
      setAviso('Preparando imagem…');
      const link = document.createElement('a');
      link.download = 'grupo03-conversas-fluxo-python.png';
      link.href = await toPng(painel.current, { pixelRatio: 1, style: { margin: '0' }, backgroundColor: '#0b0b0d' });
      link.click();
      setAviso('Imagem gerada');
    } catch { setAviso('A captura falhou. Tente novamente.'); }
  }
  return <main style={{ height: '100vh', overflow: 'auto', background: 'var(--surface-2)' }}>
    <nav style={{ display: 'flex', gap: 20, alignItems: 'center', padding: '14px 24px' }}>
      <a href="/" style={{color:'var(--pink-light)'}}>Voltar ao chat</a>
      <button onClick={exportar} style={{background:'var(--pink)', color:'white', padding:'8px 16px', borderRadius:6}}>Baixar conversas em PNG</button>
      <span role="status">{aviso}</span>
    </nav>
    <div ref={painel} style={{ width: 1320, margin: 'auto', padding: 38, background: 'var(--bg)' }}>
      <p className="eyebrow" style={{ color:'var(--pink-light)' }}>QUANTUM COMMERCE · GRUPO 03 · FIAP-STANDARD</p>
      <h1 style={{ margin: '6px 0', fontSize: 31 }}>Atendimento e decisão de cupom</h1>
      <p style={{ color:'var(--muted)', marginBottom:26 }}>Conversas reproduzidas do teste_v1.jsonl de 07/12/2026 · API do laboratório · Dados de contato ocultos</p>
      <div style={{display:'grid', gridTemplateColumns:'1fr 1fr', gap: 20}}>
        {(registros as Caso[]).map((r,i) => <section key={r.linha} style={{padding:22, border:'1px solid var(--border-2)',borderRadius:12}}>
          <header style={{display:'flex', justifyContent:'space-between', alignItems:'center',marginBottom:20}}>
            <h2 style={{fontSize:20}}>{rotulos[i]}</h2>
            <small style={{color:'var(--muted)'}}>Teste {r.linha} · {(r.latencia_ms/1000).toFixed(2).replace('.',',')} s</small>
          </header>
          <Mensagens digitando={false} rolar={false} mensagens={[
            {id:'u',papel:'usuario',texto:r.pergunta},
            {id:'a',papel:'agente',resposta:r}
          ]}/>
        </section>)}
      </div>
    </div>
  </main>;
}
