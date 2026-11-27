# RedeiTV → M3U (otimizado para SS IPTV)

Gera automaticamente uma lista **M3U** com todos os canais disponíveis em [canais.redeitv.com.br](https://canais.redeitv.com.br/categories), organizada pelas mesmas categorias do site (estados + Nacional, Kids, Internacional).

Atualiza a cada **6 horas** via GitHub Actions. Mantém canais que somem temporariamente e só remove após **6 atualizações consecutivas** sem aparecer. Canais novos são adicionados automaticamente.

---

## Uso rápido no SS IPTV

Depois de publicar o repositório no GitHub, a playlist fica disponível em:

```
https://raw.githubusercontent.com/<SEU_USUARIO>/<NOME_DO_REPO>/main/playlist.m3u
```

No SS IPTV:

1. Vá em **Listas de canais** → **Adicionar lista**
2. Cole a URL acima
3. Atualize a lista quando quiser (ou deixe o app atualizar sozinho)

---

## Características

| Recurso | Detalhe |
|---------|---------|
| Fonte | API oficial `v2.redeitv.com.br/channels` |
| Categorias | As mesmas do site (São Paulo, RJ, RS, Kids, Nacional…) |
| Logos | `tvg-logo` preenchido quando disponível |
| Persistência | Canais inativos só saem após 6 ciclos (≈ 36 h) |
| Formato | M3U padrão com `group-title`, `tvg-name`, `tvg-logo` |
| Atualização | Cron GitHub Actions a cada 6 h |

---

## Estrutura do projeto

```
.
├── src/generate_playlist.py   # script principal
├── tests/test_streams.py      # verifica se os links HLS respondem
├── data/state.json            # estado (fail_count) – gerado automaticamente
├── playlist.m3u               # lista gerada (commitada pelo Actions)
├── requirements.txt
└── .github/workflows/update-playlist.yml
```

---

## Como rodar localmente

```bash
# 1. Dependências
python -m venv .venv
source .venv/bin/activate   # Windows: .venv\Scripts\activate
pip install -r requirements.txt

# 2. Gerar a playlist
python src/generate_playlist.py

# 3. Testar se os streams estão tocando (amostra)
python tests/test_streams.py --limit 30 --sample
```

O teste faz requisição HTTP no `.m3u8`, verifica tags HLS e tenta o primeiro segmento `.ts`.

---

## Lógica de retenção de canais

1. Busca todos os canais ativos da API.
2. Canais presentes → `fail_count = 0`.
3. Canais que estavam no estado e sumiram → `fail_count += 1`.
4. Se `fail_count >= 6` → remove definitivamente da playlist.
5. Canais novos são incluídos na hora.

Isso evita que um canal saia da lista por instabilidade momentânea do streamer.

---

## Deploy no GitHub

1. Crie um repositório **público** (necessário para `raw.githubusercontent.com` funcionar sem token).
2. Faça push deste projeto.
3. Vá em **Actions** e habilite o workflow (se necessário).
4. Rode manualmente uma vez (**Run workflow**) ou aguarde o próximo ciclo de 6 h.
5. A URL da playlist será:
   ```
   https://raw.githubusercontent.com/<user>/<repo>/main/playlist.m3u
   ```

---

## Licença e aviso

Este projeto apenas agrega links públicos disponibilizados pela própria RedeiTV.  
Não hospeda conteúdo. Use de forma responsável e respeite os termos dos provedores dos streams.
