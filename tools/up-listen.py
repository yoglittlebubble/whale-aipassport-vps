#!/usr/bin/env python3
import os
CRED="/opt/aipassport/server-credentials"
UP_LOG="/tmp/aipassport-p1-up.log"
TOPIC_UP="whale/whale-p0-01/up"
user=password=None
for line in open(CRED):
    line=line.strip()
    if line.startswith("user="):
        user=line.split("=",1)[1]
    elif line.startswith("password="):
        password=line.split("=",1)[1]
if not user or not password:
    raise SystemExit("cred_parse_failed")
import paho.mqtt.client as mqtt
c=mqtt.Client(client_id="", protocol=mqtt.MQTTv311, clean_session=True)
c.username_pw_set(user, password)
def on_connect(client, userdata, flags, rc):
    if rc==0:
        client.subscribe(TOPIC_UP, qos=0)
def on_message(client, userdata, msg):
    line="%s %s"%(msg.topic, msg.payload.decode("utf-8","replace"))
    with open(UP_LOG,"a") as f:
        f.write(line+"\n")
        f.flush()
c.on_connect=on_connect
c.on_message=on_message
c.connect("127.0.0.1",1883,60)
c.loop_forever()
