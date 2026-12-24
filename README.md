# Fala Thales!

Aplicativo web progressivo (PWA), mobile-first e com fricção zero, criado para incentivar a comunicação por meio de emojis grandes em alta qualidade (Fluent 3D), frases animadas em português, alfabeto, números, sons divertidos e uma temática natalina especial com voz do Papai Noel.

**Endereço ao vivo:** https://fala-thales.web.app

## Funcionalidades

- **Navegação direta e tátil:** fileiras limpas de emojis 3D sem excesso de botões ou texto.
- **Áudio instantâneo sem sobreposição:** clicar em uma nova figura interrompe imediatamente o som anterior antes de tocar o próximo (via Web Audio API com fallback em `HTMLAudioElement`).
- **Offline e instalável (PWA):** Service Worker com cache dos ícones, catálogo, emojis em WebP e 104 áudios em MP3 (~2,99 MB no total), pronto para instalar no Android e no iOS.
- **Conforto sensorial:** volume normalizado em `-16 LUFS`, paleta acolhedora e suporte a `prefers-reduced-motion`.

## Categorias (104 itens)

- **Falar (12):** Sim, Não, Oi, Tchau, Por favor, Obrigado, Olha, Cadê?, Vamos, De novo, Espera e Ajuda.
- **Quero (12):** Água, Comer, Banheiro, Abraço, Brincar, Dormir, Mais, Acabou, Banho, Música, Livro e Passear.
- **Sentir (12):** Feliz, Triste, Bravo, Medo, Dodói, Sono, Fome, Te amo, Uau, Calma, Beijo e Parabéns.
- **ABC (26):** Alfabeto completo A–Z em blocos coloridos com mini emoji 3D, destacando a letra **T** (*"Tê! Tê de Thales... e de tartaruga!"*).
- **123 (12):** Números de 0 a 10 e *"Vamos contar juntos?"*.
- **Sons (18):** 10 animais (cachorro, gato, vaca, leão, pato, sapo, pintinho, cavalo, porco, macaco) e 8 sons/efeitos (carro, bombeiro, trem, foguete, risada, palmas, bolhas e tambor).
- **Natal (12):** Paleta verde natalina com voz de Papai Noel (Papai Noel, Árvore, Presente, Sino, Rena, Neve, Estrela, Biscoito, Floco, Feliz Natal, Trenó e Carinho).

## Estrutura

```text
public/
  index.html            # Interface mobile-first
  styles.css            # Tokens e tema acolhedor + tema natalino
  app.js                # Engine de áudio de canal único e navegação
  sw.js                 # Service Worker offline
  manifest.webmanifest  # Manifesto PWA
  catalog.json          # Catálogo final (7 categorias, 104 itens)
  audio/                # 104 áudios pré-gerados em MP3 (64 kbps mono 24 kHz)
  emojis/               # 96 emojis Fluent 3D otimizados em WebP (256x256)
  icons/                # Ícones do PWA (192, 512, maskable, apple-touch, favicon)
scripts/
  catalog_source.json   # Fonte editável do catálogo e falas
  fetch_emojis.py       # Baixa e converte os emojis Fluent 3D para WebP
  generate_audio.py     # Gera áudios em lote via Gemini TTS + sintetiza SFX suaves
  slice_all_verified.py # Corta, alinha por silêncio/transcrição e normaliza MP3s
  deploy_firebase_hosting.py # Publica public/ via API REST do Firebase Hosting
server.js               # Servidor Express leve para rodar localmente
```

## Rodar localmente

```bash
npm install
npm start
```

Depois abra `http://localhost:8080`.

## Regerar emojis ou áudios

Requer Python 3.12, `Pillow`, `ffmpeg` e a variável de ambiente `GEMINI_API_KEY`:

```bash
python3 scripts/fetch_emojis.py
python3 scripts/generate_audio.py
python3 scripts/slice_all_verified.py
```

Para só nivelar o volume e atualizar os hashes do `catalog.json` (sem API key, basta `ffmpeg`), inclusive depois de trocar um áudio ou emoji à mão:

```bash
python3 scripts/generate_audio.py --relevel
```

## Publicar no Firebase Hosting

Requer `FIREBASE_SERVICE_ACCOUNT_JSON` (com permissão de deploy no Hosting) e Python com `cryptography`:

```bash
python3 scripts/deploy_firebase_hosting.py
```
