# Team Deployment: One Collector, Many Sensors

One machine runs CatSyphon and holds all the data: the **collector**. Every machine where people or automation run coding agents sends its session logs there: a **sensor**. The collector parses and analyses everything, per sensor and across all of them.

```
 laptop          laptop          CI runner        cloud session
 [sensor]        [sensor]        [sensor]         [sensor]
     \              |               |                /
      \             |   raw log files, HTTPS        /
       +------------+---------------+--------------+
                           |
                    [ collector ]
              parse -> store -> analyse
            per sensor, per developer, in total
```

Setup is one command on the collector and one command on each sensor.

## 1. Start the collector

On the machine that will hold the data (needs Docker):

```bash
git clone https://github.com/kulesh/catsyphon.git && cd catsyphon
./catsyphon up
```

This starts PostgreSQL, the API and the web UI, runs migrations, and creates an organization and a workspace. The UI is at `http://<this-machine>:3000`.

## 2. Add a sensor

On the collector:

```bash
./catsyphon enroll
```

It prints an enrollment token and one command. Run that command on each machine to collect from. It looks like this:

```bash
mkdir -p ~/.catsyphon && curl -fsSL http://collector:3000/api/sensors/sensor.py -o ~/.catsyphon/sensor.py && python3 ~/.catsyphon/sensor.py join http://collector:3000/api --token cs_enroll_...
```

If sensors reach the collector under another name (a DNS name, a TLS proxy), pass that URL: `./catsyphon enroll https://catsyphon.example.com/api`.

The command needs only `curl` and Python 3.9 or newer. It does four things:

1. Downloads the sensor, a single Python file, from the collector.
2. Registers the machine as `<user>@<hostname>` and stores its own API key in `~/.catsyphon/config.json`, readable only by that user.
3. Hooks the sensor into Claude Code (`Stop` and `SessionEnd` in `~/.claude/settings.json`) and Codex (`notify` in `~/.codex/config.toml`), so it runs when a turn ends. Both files are backed up first. An existing Codex `notify` is left alone.
4. Ships the session logs already on the machine.

That is the whole installation. There is no daemon and nothing to keep running.

## How a sensor works

When an agent finishes a turn, the hook starts the sensor in the background and returns at once (about 100 ms), so the agent is never delayed. The sensor looks for session logs whose size or modification time changed since it last ran, sends each one whole to the collector, and exits.

The sensor does not parse anything. That is deliberate: agent log formats change often, and with parsing on the collector there is one parser to keep current instead of one per machine. Sending a log again is harmless, and sending one that has grown adds only what is new.

On each sensor:

```bash
python3 ~/.catsyphon/sensor.py status   # what is configured, what is waiting, is the collector reachable
python3 ~/.catsyphon/sensor.py ship     # ship now
python3 ~/.catsyphon/sensor.py leave    # remove the hooks and the credentials
```

For machines where no hook fires (an agent the sensor does not hook, or a build box that only archives logs), schedule `sensor.py ship --quiet` with cron or launchd.

## What the collector shows

| Question | Where |
|---|---|
| Which machines are reporting, and when did each last send? | `GET /sensors` |
| What did one machine do? | `GET /conversations?collector_id=<sensor id>`; every session view accepts the filter |
| What did one person do, across their machines? | Sessions are credited to the user the sensor runs as; filter by developer in the UI or `developer_id` in the API |
| What is happening in total? | The dashboard and project pages aggregate every sensor in the workspace |

The web UI does not have a sensors page yet; the per-sensor list is API only.

## Managing sensors

- **Add a machine**: run the join command there. The token works for any number of machines.
- **Re-join a machine**: run the join command again. It replaces that sensor's key and keeps its history.
- **Rotate the enrollment token**: `./catsyphon enroll` again. The old token stops working; sensors that already joined are unaffected, because each has its own key.
- **Remove a machine**: `sensor.py leave` on it. Its sessions stay on the collector.

## Security: read this before a team rollout

What is protected:

- A machine can join only with the enrollment token, which can only be issued from a shell on the collector.
- Each sensor has its own API key, stored hashed. A sensor can send logs and nothing else.

What is not protected yet:

- **The read API has no authentication.** Anyone who can reach the collector's port can list workspaces and read every session, including source code and anything pasted into a prompt. Until that is fixed, put the collector on a private network or behind a proxy that authenticates users.
- **Logs are stored as sent.** There is no redaction of secrets or personal data at ingestion.
- **`POST /collectors` (the older registration endpoint, used by aiobscura) accepts any caller that knows a workspace id.**
- **Traffic is plain HTTP** unless you put TLS in front. Sensors send API keys and session content, so use HTTPS for anything beyond a trusted network.

All four are tracked in the [roadmap](../strategy/2027-relevance-roadmap.md).

## TLS

Run any TLS-terminating reverse proxy in front of port 3000 and give sensors the HTTPS URL. The API lives under `/api` on the same port as the UI, so one proxy rule covers both:

```nginx
server {
    listen 443 ssl;
    server_name catsyphon.example.com;
    ssl_certificate     /etc/ssl/certs/catsyphon.crt;
    ssl_certificate_key /etc/ssl/private/catsyphon.key;
    client_max_body_size 600m;   # session logs are uploaded whole

    location / {
        proxy_pass http://localhost:3000;
        proxy_read_timeout 300s;
    }
}
```

Then: `./catsyphon enroll https://catsyphon.example.com/api`.

## Operating the collector

```bash
./catsyphon status    # containers and URL
./catsyphon logs      # backend logs
./catsyphon down      # stop; data is kept
./catsyphon reset     # delete all data
```

Back up the database:

```bash
docker compose exec -T postgres pg_dump -U catsyphon catsyphon > catsyphon-$(date +%Y%m%d).sql
```

AI tagging is optional. Set `LLM_PROVIDER`, `LLM_MODEL` and the provider's API key in `.env` before `./catsyphon up`; see `.env.example`.

## Other ways to send data

- **[aiobscura](../collectors/edge-sensors-macos.md)** parses on the developer's machine, keeps a local database and terminal UI, and forwards events. Choose it when developers want their own local view. It needs more setup, and its parser has to be kept current separately.
- **[Collector protocol](../collectors/protocol.md)** and **[SDK](../collectors/sdk.md)** for writing your own client.
