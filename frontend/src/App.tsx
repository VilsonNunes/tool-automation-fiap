import { useCallback, useRef, useState } from 'react';
import { ErroContrato, ErroHttp, enviarMensagem } from './api/chat';
import { Cabecalho } from './components/Cabecalho';
import { Composer } from './components/Composer';
import { Inspecionar, type Inspecao } from './components/Inspecionar';
import { Mensagens, type Mensagem } from './components/Mensagens';
import { TelaVazia } from './components/Sugestoes';
import { useSessao } from './hooks/useSessao';
import { useStatusBackend } from './hooks/useStatusBackend';

let contador = 0;
const novoId = () => `m${Date.now()}-${contador++}`;

function tentarJson(texto: string): unknown {
  try {
    return JSON.parse(texto);
  } catch {
    return texto;
  }
}

export default function App() {
  const { sessionId, novaSessao } = useSessao();
  const online = useStatusBackend();
  const [mensagens, setMensagens] = useState<Mensagem[]>([]);
  const [enviando, setEnviando] = useState(false);
  const [inspecao, setInspecao] = useState<Inspecao | null>(null);
  const [painelAberto, setPainelAberto] = useState(false);
  const campoRef = useRef<HTMLTextAreaElement>(null);
  const conversaRef = useRef<HTMLDivElement>(null);
  const [aviso, setAviso] = useState('');

  async function salvarConversa() {
    if (!conversaRef.current || enviando) return;
    const alvo = conversaRef.current.cloneNode(true) as HTMLDivElement;
    const walker = document.createTreeWalker(alvo, NodeFilter.SHOW_TEXT);
    for (let n = walker.nextNode(); n; n = walker.nextNode()) {
      n.textContent = (n.textContent ?? '').replace(/[\w.+-]+@[\w.-]+\.\w+/g, '[e-mail oculto]');
    }
    const titulo = document.createElement('p');
    titulo.className = 'eyebrow';
    titulo.textContent = 'Quantum Commerce · Grupo 03 · Aula 06';
    titulo.style.cssText = 'color:var(--pink-light);margin-bottom:24px;';
    alvo.prepend(titulo);
    alvo.style.cssText = 'position:fixed;left:-10000px;top:0;width:840px;padding:32px;background:var(--bg);';
    document.body.appendChild(alvo);
    try {
      const { toPng } = await import('html-to-image');
      const a = document.createElement('a');
      a.download = 'grupo03-chat-' + Date.now() + '.png';
      a.href = await toPng(alvo, {pixelRatio:1.5, style:{position:'static',margin:'0'}, backgroundColor:'#0b0b0d'});
      a.click();
      setAviso('Conversa salva');
    } catch { setAviso('Falha ao salvar a conversa'); }
    finally { alvo.remove(); }
  }

  // Respostas de uma conversa antiga (antes de "Nova conversa") são descartadas.
  const sessaoAtual = useRef(sessionId);
  sessaoAtual.current = sessionId;

  const adicionar = (m: Mensagem) => setMensagens((atual) => [...atual, m]);

  const enviar = useCallback(
    async (texto: string) => {
      const sessao = sessionId;
      adicionar({ id: novoId(), papel: 'usuario', texto });
      setEnviando(true);
      try {
        const { resposta, bruto, latenciaMs } = await enviarMensagem(sessao, texto);
        if (sessaoAtual.current !== sessao) return;
        adicionar({ id: novoId(), papel: 'agente', resposta });
        setInspecao({ bruto, latenciaMs, status: 200 });
      } catch (erro) {
        if (sessaoAtual.current !== sessao) return;
        if (erro instanceof ErroHttp) {
          adicionar({ id: novoId(), papel: 'erro', texto: erro.message, detalhe: erro.corpo.slice(0, 600) || undefined });
          setInspecao({ bruto: tentarJson(erro.corpo), latenciaMs: null, status: erro.status });
        } else {
          const texto = erro instanceof Error ? erro.message : String(erro);
          adicionar({ id: novoId(), papel: 'erro', texto });
          setInspecao({ bruto: { erro: texto }, latenciaMs: null, status: erro instanceof ErroContrato ? 200 : null });
        }
      } finally {
        if (sessaoAtual.current === sessao) setEnviando(false);
      }
    },
    [sessionId],
  );

  const novaConversa = () => {
    novaSessao();
    setAviso('');
    setMensagens([]);
    setInspecao(null);
    setEnviando(false);
    campoRef.current?.focus();
  };

  const escolherSugestao = (pergunta: string) => {
    void enviar(pergunta);
    campoRef.current?.focus();
  };

  return (
    <div className="app">
      <Cabecalho online={online} onNovaConversa={novaConversa} />

      <main className="principal">
        <div className="coluna">
          {mensagens.length === 0 && !enviando && <TelaVazia onEscolher={escolherSugestao} desabilitado={enviando} />}
          <div ref={conversaRef}><Mensagens mensagens={mensagens} digitando={enviando} /></div>
          {mensagens.length > 0 && !enviando && <div style={{display:'flex',gap:12,alignItems:'center',marginTop:16}}>
            <button type="button" className="btn btn--secundario" onClick={salvarConversa}>Salvar conversa em PNG</button>
            <small role="status">{aviso}</small>
          </div>}
        </div>
      </main>

      <div className="rodape-chat">
        <div className="coluna">
          <Inspecionar aberto={painelAberto} onAlternar={() => setPainelAberto((a) => !a)} inspecao={inspecao} />
          <Composer ref={campoRef} enviando={enviando} onEnviar={(t) => void enviar(t)} />
        </div>
      </div>

      <footer className="rodape">QUANTUM COMMERCE · GRUPO 03 · AULA 06</footer>
    </div>
  );
}
