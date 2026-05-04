# SMAg - Demo manual cu XMPP (ejabberd)

Acest ghid explica:
- instalare Docker (WSL)
- pornire ejabberd
- creare useri manual
- rulare proiect in mod manual (run_environment + run_agent)

## 1) Instalare Docker (WSL)

In terminal WSL:

```bash
sudo apt update
sudo apt install -y docker.io
sudo usermod -aG docker $USER
```

Iesi din terminal si intra din nou (sau ruleaza `newgrp docker`).

Porneste serviciul Docker:

```bash
sudo service docker start
```

Verifica:

```bash
docker --version
```

## 2) Pornire ejabberd (fara config custom)

```bash
docker rm -f ejabberd

docker run -d --name ejabberd \
  -p 5222:5222 \
  ejabberd/ecs
```

## 3) Creare useri manual

Ejabberd nu permite auto_register in acest setup, deci trebuie creati userii manual:

```bash
docker exec -it ejabberd ejabberdctl register environment localhost password
docker exec -it ejabberd ejabberdctl register blue localhost password
docker exec -it ejabberd ejabberdctl register green localhost password
```

Daca vrei alti agenti:

```bash
docker exec -it ejabberd ejabberdctl register yellow localhost password
```

## 4) Rulare manuala (terminal separat pentru fiecare agent)

Deschide 3 terminale WSL.

Terminal 1 - mediu:

```bash
python run_environment.py
```

Terminal 2 - agent blue:

```bash
python run_agent.py blue
```

Terminal 3 - agent green:

```bash
python run_agent.py green
```

### Comenzi disponibile in terminalul agentului

```
get_state
move north|south|east|west
pick <color>
drop
use north|south|east|west
transfer <points> <target_color>
help
quit | exit
```

## 5) Oprire

```bash
docker rm -f ejabberd
```

## Note
- JID-urile sunt de forma: <agent>@localhost.
- Parola este "password" (schimba in cod daca vrei alta).
- Daca schimbi domeniul XMPP, actualizeaza JID-urile in run_environment.py si run_agent.py.
