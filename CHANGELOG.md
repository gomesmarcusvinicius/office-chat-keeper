# Histórico de versões

## Ainda não lançado

- `backup --to`: um destino em disco que não existe (ou sem permissão, ou
  disco cheio) mostrava um erro técnico do Python; agora mostra uma mensagem
  clara e não deixa arquivo pela metade.

## 0.1.2

Novos comandos para descobrir falhas silenciosas e recuperar mensagens, com
ideias adaptadas do projeto ai-memory. Não muda o formato dos dados: basta
atualizar.

- **`doctor`**: autodiagnóstico que procura falhas silenciosas e mostra o
  comando que resolve cada uma: tarefa agendada apontando para um Python que
  não existe mais, permissão da pasta desfeita, backup que parou de rodar,
  arquivo permanente corrompido, registro ilegível no snapshot mais novo e
  falta de cópia de segurança recente. Só lê.
- **Registro ilegível vira alerta** (com notificação), em vez de ficar só no
  log. O alerta se resolve sozinho na próxima leitura completa.
- **`backup --to <arquivo.zip>`**: cópia consistente do arquivo permanente
  (API de backup do SQLite, conferida), das exportações e dos relatórios, sem
  os snapshots (que têm tokens).
- **`reprocess`**: relê os snapshots guardados e junta ao arquivo as mensagens
  que tinham ficado de fora, sem mexer na marca "não está mais na origem" nem
  fazer a última cópia bruta voltar para um snapshot mais velho. Simula por
  padrão; `--execute` copia o arquivo antes de gravar. Resolve o limite citado
  nas notas da 0.1.1.
- `restore-snapshot --execute` e `reprocess --execute` esperam o backup
  automático terminar (mesma trava), para não ver a fonte pela metade.

## 0.1.1

Traz uma correção importante na leitura das conversas grandes: quem usa a
0.1.0 deve atualizar.

- **Correção importante na leitura.** Quando uma conversa grande (guardada na
  pasta `.blob`) era regravada várias vezes, o leitor podia procurar o blob de
  uma versão antiga, já apagado, e a conversa ficava ilegível naquele snapshot.
  O backup seguia guardando a última versão legível, mas perdia as mensagens
  mais novas até a próxima leitura bem-sucedida. A cópia bruta nunca foi
  afetada. Correção em `_vendor` (ver `_vendor/README.md`), com teste.
- `restore-snapshot`: um banco que existe só no snapshot (como
  `claude-office-snipped-results`, que o suplemento cria sob demanda) deixa de
  bloquear a restauração e aparece como aviso na simulação. Qualquer outra
  diferença de esquema continua bloqueando.
- Plano de restauração: corrige a descrição da estratégia B (`add()`, não
  `put()`) e mostra os comandos de restauração, que já existem.
- Restauração do banco inteiro (estratégia A) testada pela primeira vez em uso
  real: devolveu duas conversas (Excel e PowerPoint) a um armazenamento que o
  Office tinha recriado vazio, e o suplemento voltou a exibi-las.
- `install-task --task-name <nome>`: a dica final de como desligar agora inclui
  o `--task-name`, com aspas quando o nome tem espaço. Antes, quem seguisse a
  dica tentava remover a tarefa de nome padrão. (Contribuição de
  HarshRajSinghania, pull request 9.)
- `--version` e o cabeçalho do `status` mostram, em uma linha, o aviso de
  projeto experimental feito por vibe coding.
- README: observação sobre o limite de 260 caracteres do Windows na instalação
  com `--user`.
- Preparação para contribuições: `CONTRIBUTING.md`, `CODE_OF_CONDUCT.md`,
  `ROADMAP.md`, modelos de issue e de pull request.

## 0.1.0

Primeira versão pública. Experimental.

- **Descoberta e snapshot.** Localiza os armazenamentos `pivot.claude.ai` do
  Office e copia as pastas brutas, somente leitura, mesmo com o Office aberto.
  Só copia quando algo mudou, reaproveita arquivos iguais entre snapshots e
  aplica retenção.
- **Leitura e exportação.** Lê as conversas do IndexedDB e exporta cada uma em
  Markdown e JSON, com as imagens como arquivos.
- **Arquivo permanente.** SQLite só de acréscimo, com histórico de versões e
  alertas de possível perda de histórico.
- **Busca.** Índice de texto completo (FTS5), sem diferenciar maiúsculas nem
  acentos.
- **Backup automático.** Tarefa por usuário no Agendador de Tarefas, sem
  administrador e sem janela.
- **Verificação periódica.** Relatório a cada execução; em perda nova, plano de
  restauração em modo simulação e notificação do Windows.
- **Restauração (experimental).** Duas estratégias manuais: restaurar o
  snapshot bruto inteiro e inserir só as conversas que faltam. Testadas apenas
  em pastas e páginas de teste.
- Sem dependências externas: o leitor de IndexedDB/LevelDB (CCL Solutions, MIT)
  vai embutido.
