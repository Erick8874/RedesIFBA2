# Café Planalto — laboratório de redes e observabilidade

Implementação do trabalho prático do PDF [Trabalho_Pratico_Monitoramento_Zabbix_Prometheus_Grafana.pdf](./Trabalho_Pratico_Monitoramento_Zabbix_Prometheus_Grafana.pdf). A aplicação, o gerador de carga, a configuração dos serviços e a automação auxiliar são escritos em Python quando apropriado; Nginx, roteadores e plataformas de monitoramento usam suas configurações nativas.

## O que está incluído

- Topologia de roteadores Linux e enlaces descrita em Containerlab; Docker Compose gerencia a loja, bancos e observabilidade, e fornece bridges Linux às quais o Containerlab conecta os roteadores. Rotas são aplicadas automaticamente ao subir o ambiente.
- Loja em três camadas: Nginx, API FastAPI instrumentada e PostgreSQL.
- Endpoints `GET /produtos`, `POST /pedidos`, `GET /health`, `GET /metrics` e `POST /admin/caos`.
- Logs JSON, métricas RED e de negócio, pool PostgreSQL e gerador contínuo de carga Python (8 req/s por padrão).
- Zabbix 7.0 LTS, banco, frontend e agentes; provisionamento por API de hosts, templates, cenário web, mapa, dashboard, ICMP (ping, perda e latência) e dependências da filial.
- Prometheus, regras de alerta, Alertmanager, blackbox exporter na filial, exporters de PostgreSQL, Nginx, host e contêineres.
- Recording rule versionada para requisições/segundo, usada no painel RED.
- Grafana provisionado por arquivos com painéis USE, RED, negócio, SLO e orçamento de erro.
- Loki e Promtail para centralização de logs. O painel RED tem link para explorar erros no Loki.
- OpenTelemetry na API com spans HTTP e PostgreSQL, enviados por OTLP ao Tempo. Logs JSON incluem trace ID e podem abrir o trace correspondente no Grafana.
- Encaminhador de notificações Python; suporta Telegram ou webhook do Discord sem credenciais versionadas.

## Requisitos para executar

- Linux com Docker Engine e Docker Compose v2.
- Containerlab instalado no host Linux.
- Permissão para usar Docker e `sudo` (o Containerlab precisa criar links e bridges no host).
- Recomendado: 4 vCPU, 8 GB de RAM livres e 40 GB de disco, como no enunciado. O conjunto completo é pesado; feche outros laboratórios antes de iniciar.
- A coleta do Promtail usa `/var/lib/docker/containers`, portanto o laboratório completo foi desenhado para Docker Engine em Linux (uma VM Linux é a opção recomendada também no Windows/macOS).

## Subida

```bash
cp .env.example .env
# Edite .env: troque todas as senhas/tokens de laboratório antes de iniciar.
make up
```

O `make up` constrói a imagem dos roteadores, inicia aplicação/monitoramento pelo Compose e implanta os roteadores e enlaces pelo Containerlab. O serviço `zabbix-provision` autentica na API do frontend e configura hosts, templates, cenário web e mapa. A primeira inicialização pode levar alguns minutos enquanto os bancos são criados.

Os bancos mantêm os dados e as senhas iniciais nos volumes. Se as variáveis de senha mudarem ou o `.env` for removido depois da primeira inicialização, `make up` sincroniza as senhas dos usuários PostgreSQL com a configuração atual antes de iniciar os serviços, sem apagar os dados. O mesmo comando redefine a senha do administrador do Grafana para o valor configurado em `GRAFANA_ADMIN_PASSWORD` (padrão `admin-local`), aguarda o frontend do Zabbix ficar saudável e executa o provisionamento. Portanto, uma senha do Grafana alterada manualmente será redefinida na próxima execução de `make up`. A senha do usuário `Admin` do Zabbix não é redefinida: configure `ZABBIX_ADMIN_PASSWORD` no `.env` com a senha atual do frontend para o provisionamento autenticar. Credenciais rejeitadas fazem o provisionamento parar imediatamente, sem repetir tentativas e bloquear a conta.

Se este laboratório já estava rodando apenas pelo Compose, faça uma parada única para recriar as bridges com nomes usados pelo Containerlab. `docker compose down` preserva os volumes:

```bash
docker compose down --remove-orphans
make up
```

```bash
docker compose ps
containerlab inspect -t cafeplanalto.clab.yml
docker compose logs -f zabbix-provision
```

Se o provisionamento do Zabbix falhar, a falha fica explícita nos logs. Depois de corrigir a causa, repita com `make provision`. O frontend padrão usa `Admin` / `zabbix`; altere a senha no primeiro acesso e sincronize `ZABBIX_ADMIN_PASSWORD` no `.env` antes de executar o provisionador.

### Interfaces locais

| Serviço | URL | Acesso inicial |
|---|---|---|
| Loja | http://127.0.0.1:8080 | sem autenticação (somente loopback) |
| Grafana | http://127.0.0.1:3000 | `admin` / valor de `GRAFANA_ADMIN_PASSWORD` |
| Zabbix | http://127.0.0.1:8081 | `Admin` / `zabbix` |
| Prometheus | http://127.0.0.1:9090 | sem autenticação (somente loopback) |
| Alertmanager | http://127.0.0.1:9093 | sem autenticação (somente loopback) |

O Tempo é consultado pelo Grafana na rede interna e não publica uma porta no host. As portas publicadas ficam limitadas a `127.0.0.1`; não exponha o laboratório à Internet.

### Consultar traces e correlacionar logs

Gere tráfego pela loja (`make demo`) e abra Grafana → **Explore** → fonte **Tempo**. Pesquise pelo serviço `cafeplanalto-api` para ver spans HTTP e chamadas PostgreSQL. Na fonte **Loki**, abra um log da API e use o link **Abrir trace** no campo `TraceID` para navegar até o trace correspondente.

## Arquitetura e endereçamento

```mermaid
flowchart LR
  subgraph Filial["Filial — 172.20.20.0/24"]
    Cliente["cliente-carga .20"]
    Blackbox["sonda / blackbox .30"]
    RF["r-filial .1"]
    Cliente --> RF
    Blackbox --> RF
  end
  subgraph Matriz["Matriz"]
    WAN["WAN 10.0.0.0/30"]
    RM["r-matriz .1"]
    subgraph Servicos["LAN Serviços — 172.20.10.0/24"]
      DNS["dns .10"]
      Web["web .20"]
      API["api .21"]
      DB["PostgreSQL .22"]
    end
    subgraph Gerencia["LAN Gerência — 172.20.99.0/24"]
      Z["Zabbix .10"]
      P["Prometheus .20"]
      A["Alertmanager .21"]
      G["Grafana .22"]
      L["Loki .23"]
    end
    RM --> DNS
    RM --> Web
    RM --> API
    RM --> DB
    RM --> Z
    RM --> P
  end
  RF --- WAN --- RM
  Web --> API --> DB
  Blackbox -->|"sondas atravessam a WAN"| Web
```

| Segmento | Endereçamento | Elementos principais |
|---|---|---|
| WAN matriz–filial | `10.0.0.0/30` | r-matriz `10.0.0.1`, r-filial `10.0.0.2` |
| Serviços | `172.20.10.0/24` | gateway `.1`, DNS `.10`, web `.20`, API `.21`, DB `.22` |
| Gerência | `172.20.99.0/24` | gateway `.1`, Zabbix `.10`, Prometheus `.20`, Alertmanager `.21`, Grafana `.22`, Loki `.23` |
| Filial | `172.20.20.0/24` | gateway `.1`, carga `.20`, sonda `.30` |
| Gerência fora de banda (Containerlab) | `172.30.0.0/24` | gateway `.254`, r-matriz `.2`, r-filial `.3` |

O Containerlab gerencia os roteadores e conecta suas interfaces às bridges Linux criadas pelo Compose: `cp-wan`, `cp-services`, `cp-mgmt` e `cp-branch`. Um container auxiliar sem tráfego mantém a bridge WAN criada, já que o Compose não materializa redes sem serviços conectados. Os nomes curtos das bridges são necessários porque interfaces Linux têm limite de 15 caracteres. Na WAN, o bridge Docker usa `10.0.0.0/29` para acomodar seu gateway `.6`; os roteadores usam `10.0.0.1/30` e `10.0.0.2/30` nas interfaces conectadas a essa bridge. A interface OOB é a interface de gerenciamento do Containerlab; Prometheus e Zabbix não estão conectados a ela. Coletores e sondas usam rotas pelo plano de dados. Nos roteadores, `eth1` é WAN, `eth2` é a LAN local e, na matriz, `eth3` é a LAN de gerência.

| Equipamento | Destino | Próximo salto |
|---|---|---|
| r-matriz | `172.20.20.0/24` | `10.0.0.2` |
| r-filial | `172.20.10.0/24` | `10.0.0.1` |
| r-filial | `172.20.99.0/24` | `10.0.0.1` |
| Hosts de serviços | `172.20.20.0/24`, `172.20.99.0/24` | `172.20.10.1` |
| Hosts da filial | `172.20.10.0/24`, `172.20.99.0/24` | `172.20.20.1` |
| Hosts de gerência | `172.20.10.0/24`, `172.20.20.0/24` | `172.20.99.1` |

Os containers usam `route-init` em um namespace de rede compartilhado para aplicar as rotas estáticas. A interface `eth0` dos roteadores é de gerenciamento OOB e `eth1` é a WAN; assim os comandos de falha do enlace continuam previsíveis. DNS da zona `cafeplanalto.lab` é servido pelo CoreDNS.

## Verificação rápida

```bash
make validate
make test
make demo
containerlab inspect -t cafeplanalto.clab.yml
docker exec clab-cafeplanalto-cliente-carga ip route
docker exec clab-cafeplanalto-cliente-carga dig loja.cafeplanalto.lab
docker exec clab-cafeplanalto-cliente-carga traceroute -n 172.20.10.20
docker exec clab-cafeplanalto-cliente-carga curl -sS -X POST \
  http://loja.cafeplanalto.lab/pedidos \
  -H 'Content-Type: application/json' \
  -d '{"produto_id":1,"quantidade":1}'
curl -s http://127.0.0.1:8080/metrics | grep -E 'http_requests_total|pedidos_criados_total|pedidos_valor_reais_total|db_pool_conexoes_em_uso'
```

O traceroute da filial deve mostrar r-filial e r-matriz antes da loja. O DNS interno resolve a loja para `172.20.10.20`.

## Falhas para ensaio

Execute um cenário por vez. Em cada bloco, aplique a falha, observe as telas pelo tempo indicado e só então execute a recuperação. Antes de começar, confira `make status` e Prometheus → **Status → Targets**.

Os ensaios cobrem: loja indisponível, banco indisponível, DNS indisponível, falha de WAN/rota, latência e perda na WAN, latência da API, taxa de erros HTTP e consumo rápido do orçamento de erro. Os alertas de taxa de erros e latência precisam de tráfego durante o teste; os comandos abaixo usam um terminal separado para gerar requisições.

#### Endereços das ferramentas

| Ferramenta | Endereço | Onde observar |
|---|---|---|
| Zabbix | `http://127.0.0.1:8081` | **Monitoring → Problems**, **Hosts → Latest data**, **Maps** e **Web** |
| Prometheus | `http://127.0.0.1:9090` | **Status → Targets/Rules**, **Alerts** e **Graph** |
| Alertmanager | `http://127.0.0.1:9093` | alertas ativos, agrupados e resolvidos |
| Grafana | `http://127.0.0.1:3000` | dashboards Café Planalto e **Explore** |

No Grafana, use **Explore → Loki** para logs e **Explore → Tempo** para traces da API e do PostgreSQL.

### 1. Queda do enlace WAN

```bash
docker exec clab-cafeplanalto-r-filial ip link set eth1 down
```

- **Zabbix:** em **Monitoring → Problems**, procure o ICMP do `r-filial`; em **Hosts → r-filial → Latest data**, confira ping, perda e tempo de resposta; em **Maps**, observe a cascata e o estado do enlace.
- **Prometheus:** em **Status → Targets**, confira as sondas da filial; em **Alerts**, observe `LojaIndisponivel`; no **Graph**, consulte `up` e `probe_success`.
- **Grafana:** abra a infraestrutura USE e os painéis das sondas da filial.
- **Loki:** em **Explore → Loki**, consulte logs associados à perda de tráfego ou indisponibilidade.

Observe imediatamente; o trigger ICMP usa o último valor (`last()`), sem período de espera. Recupere:

```bash
docker exec clab-cafeplanalto-r-filial ip link set eth1 up
```

### 2. Rota estática da filial removida

```bash
docker exec clab-cafeplanalto-r-matriz ip route del 172.20.20.0/24
```

- Confirme que a WAN continua ativa e que a filial perde conectividade:

```bash
docker exec clab-cafeplanalto-r-filial ip link show eth1
docker exec clab-cafeplanalto-cliente-carga ping -c 4 172.20.10.20
```

- **Zabbix:** diferencie o problema de rota em **Problems/Maps** de uma queda física do enlace; confira o ICMP da filial e a interface SNMP do roteador matriz.
- **Prometheus:** em **Alerts**, procure `LojaIndisponivel`; no **Graph**, consulte `probe_success`.
- **Grafana:** abra os painéis da sonda HTTP da filial e a infraestrutura USE.
- **Loki:** procure logs de erro ou falha de acesso registrados durante o teste.

Recupere:

```bash
docker exec clab-cafeplanalto-r-matriz ip route replace 172.20.20.0/24 via 10.0.0.2
```

### 3. Latência e perda na WAN

```bash
docker exec clab-cafeplanalto-r-filial tc qdisc replace dev eth1 root netem delay 300ms loss 5%
```

- **Zabbix:** em **Hosts → r-filial → Latest data**, consulte perda ICMP e latência; em **Problems**, procure problemas de perda/latência.
- **Prometheus:** no **Graph**, consulte `probe_duration_seconds` e `probe_success`; em **Alerts**, observe `LatenciaFilialElevada`.
- **Grafana:** abra o painel RED e consulte `p95 da loja vista da filial`; o painel usa a duração da sonda Blackbox da filial.
- Atenção: o histograma RED da API mede o processamento interno, não o RTT da WAN.

Observe imediatamente; o trigger ICMP usa o último valor (`last()`), sem período de espera. Remova a falha:

```bash
docker exec clab-cafeplanalto-r-filial sh -c 'tc qdisc del dev eth1 root 2>/dev/null || true'
```

### 4. Banco de dados parado

```bash
docker stop clab-cafeplanalto-db
```

- **Zabbix:** em **Problems**, procure falhas do template PostgreSQL; em **Hosts → db → Latest data**, consulte os itens do banco e a dependência da aplicação.
- **Prometheus:** no **Graph**, consulte `pg_up`; em **Status → Targets**, confirme o estado do `postgres-exporter`; em **Alerts**, aguarde `BancoIndisponivel`.
- **Grafana:** abra o painel RED da aplicação e a infraestrutura USE.
- **Loki:** em **Explore → Loki**, procure erros da API ao acessar o banco e respostas `503`.
- **Tempo:** em **Explore → Tempo**, procure traces HTTP com spans PostgreSQL em erro.

Recuperação:

```bash
make restore-db
```

### 5. API lenta e latência p95

Terminal 1:

```bash
make chaos-latency
```

Terminal 2 — mantenha as requisições até o alerta ficar ativo; interrompa com `Ctrl+C`:

```bash
while true; do curl -sS -o /dev/null http://127.0.0.1:8080/produtos || true; done
```

Observe `LatenciaP95Elevada`, `LatenciaFilialElevada`, o painel RED e o cenário web do Zabbix. As regras usam uma janela móvel de 5 minutos, mas `for: 0s`; mantenha o tráfego para que a expressão tenha dados. Depois interrompa o gerador e recupere:

- **Zabbix:** em **Problems**, procure problemas do cenário web; em **Hosts → web → Latest data**, confira tempo de resposta e status.
- **Prometheus:** em **Alerts**, procure `LatenciaP95Elevada` e `LatenciaFilialElevada`. No **Graph**, use:

```promql
histogram_quantile(0.95, sum by (le, rota) (rate(http_request_duration_seconds_bucket[5m])))
```

- **Grafana:** abra o dashboard da aplicação RED e o painel de SLO de latência.
- **Loki:** procure logs com rota e duração para correlacionar respostas lentas.
- **Tempo:** procure traces da API com duração elevada.

```bash
make chaos-reset
```

### 6. Erros HTTP e consumo rápido do orçamento de erro

Terminal 1:

```bash
make chaos-errors
```

Terminal 2 — mantenha as requisições até os alertas ficarem ativos; interrompa com `Ctrl+C`:

```bash
while true; do curl -sS -o /dev/null http://127.0.0.1:8080/produtos || true; done
```

Observe `TaxaDeErroElevada` e `ConsumoRapidoOrcamentoErro`, além das respostas 5xx no painel RED e no Loki. Os alertas usam `for: 0s`; mantenha o tráfego para que a expressão tenha dados. Depois interrompa o gerador e recupere:

- **Zabbix:** em **Problems**, procure falhas do cenário web; em **Hosts → web → Latest data**, confira status HTTP.
- **Prometheus:** em **Alerts**, procure `TaxaDeErroElevada` e `ConsumoRapidoOrcamentoErro`. No **Graph**, use:

```promql
100 * sum(rate(http_requests_total{status=~"5.."}[5m]))
/ clamp_min(sum(rate(http_requests_total[5m])), 0.001)
```

- **Grafana:** abra o painel RED para respostas 5xx e o painel de consumo do orçamento de erro.
- **Loki:** procure registros com status `500` e `trace_id`.
- **Tempo:** procure traces HTTP com respostas de erro.

```bash
make chaos-reset
```

Os alvos `make chaos-*` leem `ADMIN_TOKEN` do `.env`.

### 7. DNS parado

```bash
docker stop clab-cafeplanalto-dns
```

- **Zabbix:** em **Problems**, procure falha de resolução ou cenário web por nome; em **Hosts → dns → Latest data**, confira o estado do DNS.
- **Prometheus:** em **Status → Targets**, procure `blackbox-dns-filial`; em **Alerts**, observe `DNSIndisponivel`. No **Graph**, use `probe_success{job="blackbox-dns-filial"}`.
- **Grafana:** abra o painel da sonda DNS na infraestrutura USE.
- **Loki:** procure falhas de resolução registradas pelo cliente de carga.

Teste adicional:

```bash
docker exec clab-cafeplanalto-cliente-carga dig loja.cafeplanalto.lab
```

Recupere e reanexe o agente/helper ao namespace atualizado:

```bash
make restore-dns
```

### 8. Loja indisponível

```bash
docker stop clab-cafeplanalto-web
```

- **Zabbix:** em **Problems**, procure falha do cenário web; em **Hosts → web → Latest data**, confira o cenário HTTP; em **Maps**, observe a loja indisponível.
- **Prometheus:** em **Alerts**, procure `LojaIndisponivel`; em **Status → Targets**, confira a sonda HTTP da filial. No **Graph**, use `probe_success{job="blackbox-http-filial"}`.
- **Grafana:** abra o painel RED da aplicação e o SLO de disponibilidade.
- **Loki:** procure logs do Nginx e da API relacionados à indisponibilidade.
- **Tempo:** confira a redução ou ausência de novos traces HTTP durante a parada.

Observe imediatamente; os alertas usam `for: 0s`. Recupere e reanexe os serviços que compartilham a rede do container:

```bash
docker start clab-cafeplanalto-web
docker compose up -d --force-recreate route-init-web nginx-exporter zabbix-agent-web
```

Sempre confirme que o cenário foi resolvido antes de começar outro. Os alertas possuem tempos `for` e a taxa/latência usa janelas móveis; a recuperação não apaga os pontos históricos. Pare o ambiente sem apagar os dados com `make down`; os volumes são preservados.

## Alertas e notificações

Alertmanager agrupa alertas e os encaminha ao serviço Python `notifier`. Neste laboratório não serão configurados Telegram nem Discord: os alertas continuam visíveis no Prometheus, Alertmanager, Grafana e Zabbix, mas não haverá envio externo; o notifier registra um aviso no log local. Se um canal for configurado futuramente, use `.env` (`TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID` ou `DISCORD_WEBHOOK_URL`) e recrie o serviço com `docker compose up -d --force-recreate notifier`. A ação Telegram do Zabbix só é criada quando as duas variáveis Telegram estão preenchidas; depois rode `make provision`. A senha de administrador inicial do Zabbix é `zabbix`; troque-a na interface e atualize `ZABBIX_ADMIN_PASSWORD` no `.env`.

## Limites conhecidos / validação ao vivo

- O provisionador importa templates oficiais embarcados no Zabbix 7.0; confirme os templates e a versão exibidos no log durante a primeira subida. Se os nomes dos templates variarem na imagem atual, ajuste as candidatas em `zabbix/provision/provision.py` e rode `make provision`.
- O Zabbix provisiona SNMP, descoberta por template, ICMP (ping, perda e latência) nos roteadores e hosts da filial, dependências, cenário HTTP em dois passos, mapa com estado de enlaces e dashboard de infraestrutura. Valide a descoberta de interfaces SNMP após alguns ciclos.
- O Prometheus coleta a VM Docker pelo node_exporter e os recursos dos containers pelo cAdvisor. Não confunda métricas da VM com métricas individuais de roteador: Zabbix/SNMP e blackbox cobrem os elementos de rede.
- O dashboard SLO calcula janelas móveis de sete dias, alinhadas à retenção do Prometheus. Em um laboratório recém-iniciado, os valores representam apenas o período desde o início da coleta.
- O Tempo recebe traces distribuídos da API e PostgreSQL via OTLP; consulte-os em Grafana → Explore → Tempo. O trace ID também aparece nos logs JSON da API e cria um link do Loki para o trace.
- Zabbix Proxy não faz parte desta entrega.
- O canal real de alerta requer credenciais fornecidas pela dupla e não pode vir preenchido no repositório.

## Desenvolvimento Python

```bash
python3 -m venv .venv
. .venv/bin/activate
pip install -r requirements-dev.txt
make test
```

## Arquivos relevantes

- `cafeplanalto.clab.yml`: roteadores, links WAN/LAN e endereçamento OOB.
- `compose.yaml`: aplicação, serviços de monitoramento e bridges Docker para a topologia.
- `app/main.py`: API, acesso PostgreSQL, logs e métricas.
- `app/load_generator.py`: cliente contínuo da filial.
- `prometheus/`, `alertmanager/`, `grafana/`, `loki/`: regras, provisionamento e painéis em código.
- `zabbix/provision/`: provisionamento automatizado via API JSON-RPC.
- `report.md`: relatório técnico editável para completar com evidências do ensaio.
