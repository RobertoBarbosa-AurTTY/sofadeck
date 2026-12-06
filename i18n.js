// The pages are written in Brazilian Portuguese; phones in any other language
// get English. t('texto {0}', x) translates a string used from JavaScript, and
// the static text of the page is translated once it has loaded.
(() => {
  const pt = (navigator.language || '').toLowerCase().startsWith('pt');
  const EN = {
    // main page
    'Áudio desligado': 'Audio off', 'Conectando…': 'Connecting…', 'Tocando': 'Playing', 'Tocando (Opus)': 'Playing (Opus)',
    'Reconectando…': 'Reconnecting…', 'Tocar áudio': 'Play audio', 'Volume do PC': 'PC volume', 'PC mudo': 'PC muted', 'PC –': 'PC –',
    'Ajustes': 'Settings', 'Energia': 'Power', 'Atraso do áudio': 'Audio delay', 'Mínimo': 'Minimum', 'Normal': 'Normal',
    'Estável': 'Stable', 'Velocidade do mouse': 'Mouse speed', 'Mostrar o que está tocando': 'Show what is playing',
    'Botões do app em foco': 'Buttons for the focused app', 'Instalar como app': 'Install as an app',
    'Recursos extras (instalar como app, compartilhar com o PC, microfone, webcam, mouse no ar e áudio mais leve) precisam do modo seguro. Na primeira vez o navegador mostra um aviso: toque em "Avançado" e depois em "Continuar".':
      'Extras (install as an app, share to the PC, microphone, webcam, air mouse and lighter audio) need secure mode. The first time, the browser shows a warning: tap "Advanced", then "Proceed".',
    'Ativar recursos extras': 'Turn on extras',
    'Arraste para mover · Toque = clique · 2 dedos = rolar': 'Drag to move · Tap = click · 2 fingers = scroll',
    '2 dedos tocando = botão direito · Toque duplo e arraste = segurar': '2-finger tap = right click · Double-tap and drag = hold',
    'Esquerdo': 'Left', 'Direito': 'Right', 'Controle PS2': 'PS2 pad', 'Controle SNES': 'SNES pad',
    'Teclado': 'Keyboard', 'Janela': 'Window', 'Apps': 'Apps', 'Abrir aplicativo': 'Open an app',
    'Câmera do celular como webcam do PC': "The phone's camera as the PC's webcam", 'Trocar de câmera': 'Switch camera',
    'Desligar a câmera': 'Turn the camera off', 'Sem permissão para a câmera': 'No permission for the camera',
    'A câmera precisa dos recursos extras (Ajustes → Ativar recursos extras)': 'The camera needs the extras (Settings → Turn on extras)',
    'Webcam ligada: escolha a câmera "sofadeck" no app do PC': 'Webcam on: pick the "sofadeck" camera in the PC app',
    'Outro celular já está usando a câmera': 'Another phone is already using the camera',
    'O PC não tem a câmera virtual (veja o README)': "The PC has no virtual camera (see the README)",
    'Digite e envie para o PC': 'Type and send to the PC', 'Enviar': 'Send', 'Enter': 'Enter', 'Apagar': 'Backspace',
    'Esc': 'Esc', 'Tab': 'Tab', 'Espaço': 'Space', 'Esquerda': 'Left', 'Cima': 'Up', 'Baixo': 'Down', 'Direita': 'Right',
    'Tela cheia': 'Fullscreen', 'Para o PC': 'To PC', 'Do PC': 'From PC', 'Arquivo': 'File',
    'Copiar do celular para o PC': 'Copy from the phone to the PC', 'Copiar do PC para o celular': 'Copy from the PC to the phone',
    'Enviar arquivo para o PC': 'Send a file to the PC',
    'Escreva no campo ou copie algo no celular antes': 'Type in the box or copy something on the phone first',
    'Copiado no PC: é só colar lá': 'Copied on the PC: just paste it there', 'A área de transferência do PC está vazia': "The PC's clipboard is empty",
    'Copiado no celular': 'Copied on the phone', 'Coloquei no campo de texto': 'Put it in the text box',
    'Enviando {0} arquivo(s)…': 'Sending {0} file(s)…', 'Salvo em Downloads/sofadeck: {0}': 'Saved to Downloads/sofadeck: {0}',
    '{0} arquivo(s)': '{0} file(s)', 'Não consegui enviar': "Couldn't send it", 'Abrindo no PC…': 'Opening on the PC…',
    'Texto copiado no PC': 'Text copied on the PC', 'Enviado ao PC': 'Sent to the PC', 'Pareie este celular primeiro': 'Pair this phone first',
    'Buscar aplicativo': 'Search apps', 'Voltar': 'Back', 'Carregando…': 'Loading…', 'Todos': 'All', 'Jogos': 'Games',
    'Internet': 'Internet', 'Multimídia': 'Media', 'Gráficos': 'Graphics', 'Escritório': 'Office', 'Desenvolvimento': 'Development',
    'Sistema': 'System', 'Utilitários': 'Utilities', 'Outros': 'Other', 'Favoritos': 'Favourites', 'Recentes': 'Recent',
    'Todos os apps': 'All apps', 'Segure um app para fixá-lo aqui': 'Hold an app to pin it here',
    'Não consegui carregar os aplicativos': "Couldn't load the apps", 'Nenhum aplicativo encontrado': 'No apps found',
    'Abrindo {0}…': 'Opening {0}…', 'Fixado: {0}': 'Pinned: {0}', 'Desafixado: {0}': 'Unpinned: {0}',
    'Minimizar': 'Minimize', 'Maximizar': 'Maximize', 'Restaurar': 'Restore', 'Fechar': 'Close', 'Forçar fechar': 'Force close',
    'Forçar fechar encerra o programa na hora, sem salvar.': 'Force close ends the program at once, without saving.',
    'Minimizadas — toque para trazer de volta': 'Minimized — tap to bring back', 'Nenhuma janela em foco': 'No focused window',
    'Não consegui consultar o PC.': "Couldn't reach the PC.", 'Toque de novo em "{0}" para confirmar.': 'Tap "{0}" again to confirm.',
    'Fechando a janela…': 'Closing the window…', 'Forçando o fechamento…': 'Force closing…', 'Minimizando…': 'Minimizing…',
    'Pronto': 'Done', 'Trazendo a janela de volta…': 'Bringing the window back…',
    'Energia do PC': 'PC power', 'Bloquear': 'Lock', 'Suspender': 'Suspend', 'Hibernar': 'Hibernate', 'Reiniciar': 'Restart',
    'Desligar': 'Power off', 'Bloqueando o PC…': 'Locking the PC…', 'Suspendendo o PC…': 'Suspending the PC…',
    'Hibernando o PC…': 'Hibernating the PC…', 'Reiniciando o PC…': 'Restarting the PC…', 'Desligando o PC…': 'Powering off the PC…',
    'Hibernar não está configurado neste PC (falta a retomada pela swap).': "Hibernate isn't set up on this PC (it can't resume from swap).",
    'Anterior': 'Previous', 'Tocar/pausar': 'Play/pause', 'Próxima': 'Next', 'Posição': 'Position',
    'Recarregar': 'Reload', 'Nova aba': 'New tab', 'Fechar aba': 'Close tab', 'Reabrir aba': 'Reopen tab', 'Mudo': 'Mute',
    'Abrir controle PS2': 'Open PS2 pad', 'Abrir controle SNES': 'Open SNES pad',
    'Mouse no ar': 'Air mouse', 'Mouse no ar (giroscópio)': 'Air mouse (gyroscope)',
    'Encoste o dedo no touchpad e aponte o celular': 'Rest a finger on the touchpad and point the phone',
    'Microfone do celular no PC': "Phone's microphone on the PC", 'O microfone precisa dos recursos extras (Ajustes → Ativar recursos extras)': 'The microphone needs the extras (Settings → Turn on extras)',
    'Microfone ligado. Dica: pare o áudio do celular para não dar eco': "Microphone on. Tip: stop the phone's audio to avoid echo",
    'Microfone ligado: escolha "Microfone do celular" no app': 'Microphone on: pick "Microfone do celular" in your app',
    'Outro celular já está usando o microfone': 'Another phone is already using the microphone',
    'O PC não conseguiu criar o microfone': "The PC couldn't create the microphone", 'Sem permissão para o microfone': 'No permission for the microphone',
    // gamepad
    'Gire o celular para a horizontal 📱↻': 'Turn the phone sideways 📱↻', 'Voltar ao PC': 'Back to the PC',
    'Modo do controle': 'Pad mode', 'Teclas': 'Keys', 'Controle': 'Pad', 'J{0}': 'P{0}', 'Você é o jogador {0}': 'You are player {0}',
    'O PC não deixou criar o controle virtual (veja o README)': "The PC didn't allow the virtual pad (see the README)",
    'Modo teclas: aperta as teclas do teclado (para emuladores)': 'Keys mode: presses keyboard keys (for emulators)',
    'Modo controle: o PC vê um controle de Xbox': 'Pad mode: the PC sees an Xbox controller',
    'Volante: incline o celular': 'Wheel: tilt the phone', 'O volante precisa dos recursos extras (Ajustes → Ativar recursos extras)': 'The wheel needs the extras (Settings → Turn on extras)',
    'Volante ligado: segure reto e incline para virar': 'Wheel on: hold it level and tilt to steer',
  };
  window.LANG = pt ? 'pt' : 'en';
  window.t = (s, ...args) => {
    let out = (!pt && EN[s]) || s;
    args.forEach((a, i) => { out = out.replace('{' + i + '}', a); });
    return out;
  };
  if (pt) return;
  document.documentElement.lang = 'en';
  const translate = () => {
    const walk = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    for (let n; (n = walk.nextNode());) {
      const key = n.nodeValue.trim();
      if (key && EN[key] && !n.parentElement.closest('script, style')) n.nodeValue = n.nodeValue.replace(key, EN[key]);
    }
    for (const el of document.querySelectorAll('[aria-label], [placeholder]')) {
      for (const attr of ['aria-label', 'placeholder']) {
        const v = el.getAttribute(attr);
        if (v && EN[v]) el.setAttribute(attr, EN[v]);
      }
    }
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', translate);
  else translate();
})();
