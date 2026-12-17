# Machado Fintech — Manual de hospedagem gratuita

Feito em 17/12/2026, depois de configurar Neon, Upstash e Render com sucesso.
Nenhum valor secreto neste manual: onde está `SUA_SENHA`, o valor fica só nos seus arquivos e nas telas dos serviços.

## Visão geral

Aplicação pessoal, usada cerca de uma vez por mês. Arquitetura gratuita escolhida:

- **Banco PostgreSQL:** Neon (gratuito permanente, não expira em 30 dias — quem expira é o PostgreSQL gratuito do Render, por isso o banco não fica lá)
- **Redis:** Upstash (gratuito)
- **API Python/FastAPI:** Render (gratuito, dorme sem uso e acorda em cerca de um minuto)
- **Web React/Next.js:** Vercel (ainda a fazer)

A API é um repositório separado. O front-end é um monorepo com Turborepo.
Comandos locais da API: `make dev` roda `poetry run fastapi dev app/main.py`; `make prod` roda `poetry run uvicorn --env-file .env.prod app.main:app`.

## 1) Neon — banco PostgreSQL

1. Criar conta em neon.tech (GitHub ou Google).
2. Criar projeto `machado-fintech`, região São Paulo (sa-east-1).
3. Em Services, deixar selecionado **somente Postgres database**. O Better Auth é para autenticação de usuários e não é necessário.
4. Ignorar o “agent prompt” que aparece depois da criação: é um texto para colar em assistente de código, não é obrigatório.
5. Clicar em **Connect** para ver a connection string. A senha fica escondida com asteriscos; **Show password** mostra e **Copy snippet** copia a string inteira com a senha.

### Connection pooling: duas versões da mesma string

São dois caminhos para o mesmo banco, mesmo usuário e senha:

- **Sem pooling** (host direto, sem `-pooler`): conexão direta. Usar local para rodar o Alembic e na IDE (PyCharm) para olhar as tabelas. Migration com pooling pode falhar ou travar.
- **Com pooling** (host com `-pooler`): passa por um intermediário que organiza conexões. Usar na API rodando no Render.

O projeto usa `postgresql+psycopg` (não asyncpg). Manter esse começo nas duas versões.
A URL termina com `?sslmode=require`, colado depois do nome do banco. Remover `channel_binding=require` do final, o psycopg pode estranhar esse parâmetro.

### .env.prod local (versão para Alembic)

```env
POSTGRES_USER=neondb_owner
POSTGRES_PASSWORD=SUA_SENHA
POSTGRES_DB=neondb
POSTGRES_HOST=ep-XXXX.c-2.sa-east-1.aws.neon.tech
DATABASE_URL="postgresql+psycopg://${POSTGRES_USER}:${POSTGRES_PASSWORD}@${POSTGRES_HOST}/${POSTGRES_DB}?sslmode=require"
```

Local, a URL montada por partes funciona porque o arquivo `.env` monta as variáveis.

### Se deletar o compute sem querer

Deletar o compute não apaga os dados: o compute é só o motor, os dados ficam na branch.
Recriar em **Branches > production > Add compute**, manter o tamanho padrão. O host muda, porque o nome do compute entra no endereço — atualizar `POSTGRES_HOST`, `DATABASE_URL` e a conexão da IDE com o host novo.

### Conexão na IDE (PyCharm)

Criar uma nova Data Source PostgreSQL, sem mexer na conexão localhost existente:

- Name: `neon-machado-fintech`
- Host: host direto do Neon, sem `-pooler`
- Port: `5432`
- User: `neondb_owner`
- Password: senha do Neon, colada direto na IDE
- Database: `neondb`
- Aba SSH/SSL: marcar **Use SSL**, modo `require`
- **Test Connection** e depois **OK**

## 2) Upstash — Redis

1. Criar conta em upstash.com (GitHub ou Google).
2. **Create Database**: nome `machado-fintech`, tipo Redis, região mais perto do Brasil (São Paulo se tiver, senão US East), plano Free.
3. Ele mostra uma URL começando com `rediss://` (com dois s: é Redis com TLS, o Upstash exige).

O código da API já estava pronto: se existir `REDIS_URL`, usa `redis.from_url`; senão, cai para host e porta. Então basta adicionar no `.env.prod`:

```env
REDIS_HOST="SEU_HOST.upstash.io"
REDIS_PORT=6379
REDIS_URL="rediss://default:SUA_SENHA@SEU_HOST.upstash.io:6379"
```

O `REDIS_HOST` é só a parte do meio da URL, sem `rediss://`, sem senha e sem `:6379` no final. Manter `REDIS_CACHE_TTL_SECONDS` como estava.

## 3) Render — API

Se o login com GitHub falhar com aviso de extensão ou bloqueador de anúncios, tentar janela anônima ou entrar com Google. O GitHub pode ser conectado depois, dentro do painel, para acessar o repositório.

1. **New + > Web Service**
2. Source Code: GitHub, selecionar o repositório da API (liberar o acesso se não aparecer).
3. Preencher:
   - Name: `machado-fintech-api`
   - Region: Oregon ou Ohio, tanto faz para uso uma vez por mês
   - Branch: a que será publicada
   - Root Directory: vazio (a API é um repositório separado, não está no monorepo)
   - Runtime: Python
   - Build Command: `pip install poetry && poetry install --no-root`
   - Start Command: `poetry run uvicorn app.main:app --host 0.0.0.0 --port $PORT`
   - Instance Type: Free
4. Cadastrar as variáveis de ambiente (abaixo) antes de criar.
5. **Create Web Service** e acompanhar os logs.

O `--env-file .env.prod` não vai para o Render: lá as variáveis são cadastradas na tela do serviço. O `--host 0.0.0.0 --port $PORT` é obrigatório, porque o Render escolhe a porta.
No plano Free, a API dorme depois de 15 minutos sem uso e demora cerca de um minuto para acordar. Esperado para uso uma vez por mês.
Testar abrindo a URL do serviço com `/docs` no final: se abrir a documentação do FastAPI, a API está no ar.

Deploy automático: o Render já publica a cada push na branch escolhida. GitHub Actions só valeria para rodar testes ou migrations antes de publicar (via Deploy Hook guardado como secret no GitHub, desligando o auto-deploy para não publicar duas vezes). Decisão: primeiro o deploy simples, Actions depois se fizer sentido.

### Variáveis de ambiente no Render

Cadastrar uma por uma em Environment Variables, sem aspas no valor.

**Regra que evita o erro mais comum:** no Render não tem arquivo `.env` montando a URL por partes. Cada variável chega crua. Então a `DATABASE_URL` vai **completa**, sem `${...}` dentro. Foi exatamente esse o erro do primeiro deploy: `failed to resolve host '${POSTGRES_HOST}'`.

Banco (Neon, com pooling):

```env
POSTGRES_HOST=ep-XXXX-pooler.c-2.sa-east-1.aws.neon.tech
POSTGRES_USER=neondb_owner
POSTGRES_PASSWORD=SUA_SENHA
POSTGRES_DB=neondb
DATABASE_URL=postgresql+psycopg://neondb_owner:SUA_SENHA@ep-XXXX-pooler.c-2.sa-east-1.aws.neon.tech/neondb?sslmode=require
```

Usar o host do compute atual, com `-pooler` depois do nome do compute. Não reaproveitar host de compute deletado.

Redis (Upstash):

```env
REDIS_URL=rediss://default:SUA_SENHA@SEU_HOST.upstash.io:6379
REDIS_HOST=SEU_HOST.upstash.io
REDIS_PORT=6379
REDIS_CACHE_TTL_SECONDS=mesmo valor do .env.prod
```

Aplicação: copiar do `.env.prod`, uma linha por variável: `SECRET_KEY`, `ALGORITHM`, `ACCESS_TOKEN_EXPIRE_MINUTES` e as três variáveis `RECEIPT_`.

### Se o deploy falhar na conexão com o banco

Olhar os logs nesta ordem:

1. `${...}` sobrando na `DATABASE_URL`: trocar pela URL completa.
2. Host antigo (de compute deletado): atualizar `POSTGRES_HOST` e `DATABASE_URL` com o host novo e `-pooler`.
3. `password authentication failed`: conferir se a senha é a atual do Neon.
4. `sslmode` faltando: a URL termina em `?sslmode=require`.

Depois de corrigir variável, salvar e fazer Manual Deploy para reiniciar com os valores novos.

## 4) Segurança — pendências

- Não mandar foto de tela com segredo aparecendo, nem colar senha ou `SECRET_KEY` em chat.
- Em 17/12/2026, fotos mostraram a `SECRET_KEY` e a senha do Neon. **Trocar as duas** (rotação ainda pendente):
  - Senha do Neon: **Reset password** na branch, atualizar `.env.prod`, Render e conexão da IDE.
  - `SECRET_KEY`: gerar nova na máquina, por exemplo `python -c "import secrets; print(secrets.token_urlsafe(32))"`, atualizar `.env.prod` e Render.
- Conferir que arquivos com segredo estão fora do Git (`.gitignore`) antes de qualquer commit.
- Fazer backup dos dados de vez em quando, porque regras de plano gratuito podem mudar.