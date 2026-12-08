import {useEffect,useRef} from 'react';
import {ArrowUpRight,X} from 'lucide-react';
export type GuideKind='ai'|'layers';
export default function SetupGuide({kind,onClose}:{kind:GuideKind;onClose:()=>void}){
  const panel=useRef<HTMLElement>(null);
  useEffect(()=>{
    const previous=document.activeElement as HTMLElement|null;
    panel.current?.focus();
    const key=(event:KeyboardEvent)=>{
      if(event.key==='Escape')onClose();
      if(event.key==='Tab'){
        const items=panel.current?.querySelectorAll<HTMLElement>('button,a[href],input,select,textarea,[tabindex="0"]');
        if(!items?.length)return;
        const first=items[0],last=items[items.length-1];
        if(event.shiftKey&&(document.activeElement===first||document.activeElement===panel.current)){event.preventDefault();last.focus();}
        else if(!event.shiftKey&&document.activeElement===last){event.preventDefault();first.focus();}
      }
    };
    document.addEventListener('keydown',key);
    return()=>{document.removeEventListener('keydown',key);previous?.focus();};
  },[onClose]);
  return <div className="modal-backdrop" onClick={onClose}><section ref={panel} tabIndex={-1} className="setup-modal" role="dialog" aria-modal="true" aria-labelledby="setup-title" onClick={event=>event.stopPropagation()}>
    <button className="modal-close icon-btn" aria-label="Close setup guide" onClick={onClose}><X size={20}/></button>
    <span className="eyebrow">STEP-BY-STEP SETUP</span>
    <h2 id="setup-title">{kind==='ai'?'Connect AI to your research':'Add a research layer'}</h2>
    {kind==='ai'?<>
      <p>AI can help explain a completed comparison. The map and calculations work without it.</p>
      <ol className="setup-steps">
        <li><h3>Create an OpenAI API key</h3><p>Open the API dashboard and create a key for your project. Keep the key on your computer; do not paste it into this chat or the browser.</p><a href="https://platform.openai.com/api-keys" target="_blank" rel="noreferrer">Open API keys<ArrowUpRight size={13}/></a></li>
        <li><h3>Open the project's .env file</h3><p>In Terminal, open this project folder. Run these commands to create the file if needed, then open it in TextEdit. An existing file is preserved.</p><pre>cp -n .env.example .env{`\n`}open -a TextEdit .env</pre></li>
        <li><h3>Add your key and a model</h3><p>Replace the example key below with your own. The model shown supports the response format this app needs; your OpenAI project must have access to it.</p><pre>OPENAI_API_KEY=paste-your-api-key-here{`\n`}OPENAI_MODEL=gpt-5.4-mini</pre><a href="https://developers.openai.com/api/docs/models/gpt-5.4-mini" target="_blank" rel="noreferrer">Check model support<ArrowUpRight size={13}/></a></li>
        <li><h3>Save and restart the local server</h3><p>Stop the running app in its Terminal with Ctrl+C, then run <code>npm start</code> from the project folder. If Codex started the server, ask Codex to restart it after saving your file.</p><p>Reload the browser. “AI not configured” disappears once both settings are present; a successful request confirms the key and model work.</p></li>
        <li><h3>Try it on a real result</h3><p>Open Analysis, choose layers and an area, and select Run analysis. Then open Insights, enter a question and select Generate insights. This sends the question, result summary and source details to OpenAI; API usage may be charged.</p></li>
      </ol>
      <details className="setup-troubleshooting"><summary>If it does not connect</summary><p>HTTP 401 usually means the key is invalid. HTTP 403 or 404 can mean the project cannot use that model. HTTP 429 can mean an API usage or rate limit. Check the account, model access and error message, then retry.</p><p>The app only sends a request when you select Generate insights.</p></details>
    </>:<>
      <p>The crater and land-cover layers are ready. Other sources need a downloaded data file and an importer before they can appear on the map.</p>
      <ol className="setup-steps">
        <li><h3>Choose a source</h3><p>Open Sources and select the dataset you want, such as water history, forests or roads. Read its download status and How to add this layer.</p></li>
        <li><h3>Get the original data file</h3><p>Follow Source website to the publisher. Download data covering Quảng Trị for the dates you need. Use a GeoTIFF for pixel-based maps or GeoJSON for points, lines and areas when available. Keep the original file and its use terms.</p></li>
        <li><h3>Put it in the listed folder</h3><p>The source's setup notes give a folder under <code>data/raw/manual/</code>. Keep the original filename. An interactive website or screenshot alone cannot be used for measurements.</p></li>
        <li><h3>Check the file</h3><p>Copy the command from that source's setup notes into Terminal. Replace its example filename with your real filename. The check records the file format, location settings and checksum.</p><pre>.venv/bin/python scripts/validate_source.py SOURCE_ID PATH_TO_FILE</pre><p>This step checks the file. It does not add a visible map layer.</p></li>
        <li><h3>Connect it to the app</h3><p>A source-specific importer still needs to prepare the map display and, where possible, the data used for calculations. Ask Codex to connect the validated file, check its dates, units and coverage, and add the result to the layer list.</p><p>A useful request: “Add this validated source to RENEW. Keep its original file, source details and missing-data values. Enable analysis only for calculations this dataset supports.”</p></li>
        <li><h3>Check the new layer</h3><p>Reload the app. Confirm the date, map location, colours and source details. The layer's View, Inspect and Analyze labels show which actions are supported.</p></li>
      </ol>
      <details className="setup-troubleshooting"><summary>Restore the two existing layers</summary><p>If you already have their original downloaded files, rebuild them with:</p><pre>.venv/bin/python scripts/acquire.py --prepare-only</pre><p>If the originals are missing, use <code>.venv/bin/python scripts/acquire.py</code> to download and prepare them.</p></details>
    </>}
    <button className="primary-button" onClick={onClose}>Back to the map</button>
  </section></div>;
}
