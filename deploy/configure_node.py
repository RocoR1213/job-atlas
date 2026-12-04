"""在已安装发行包的三台节点上生成集群配置和 systemd 服务。"""
from pathlib import Path
import shutil
import socket
import subprocess
import xml.etree.ElementTree as ET

HOSTS = {"master": "192.168.0.173", "worker-0001": "192.168.0.153", "worker-0002": "192.168.0.164"}
NODE = socket.gethostname()
H = "/opt/bigdata/hadoop-3.5.0"
S = "/opt/bigdata/spark-4.1.2-bin-hadoop3"
JAVA = "/usr/lib/jvm/java-17-openjdk-amd64"
VENV = "/opt/bigdata/venv/bin/python"
BASE = "/var/lib/job-atlas"
CONF = Path(H, "etc/hadoop")
UNIT = Path("/etc/systemd/system")
WORKERS = [h for h in HOSTS if h != "master"]


def write(path, content):
    path = Path(path)
    if path.exists() and path.read_text() != content:
        backup = path.with_name(path.name + ".pre-job-atlas")
        if not backup.exists():
            shutil.copy2(path, backup)
    path.write_text(content, encoding="utf-8")


def settings(name, values):
    root = ET.Element("configuration")
    for key, value in values.items():
        prop = ET.SubElement(root, "property")
        ET.SubElement(prop, "name").text = key
        ET.SubElement(prop, "value").text = str(value)
    ET.indent(root)
    write(CONF / (name + "-site.xml"), ET.tostring(root, encoding="unicode") + "\n")


def service(name, command):
    prereq = "job-atlas-ports.service" if NODE == "master" else ""
    write(UNIT / f"job-atlas-{name}.service", f"""[Unit]
Description=Job Atlas {name}
Wants=network-online.target
After=network-online.target {prereq}
Requires={prereq}

[Service]
User=jobatlas
Group=jobatlas
WorkingDirectory={BASE}
EnvironmentFile=/etc/job-atlas.env
ExecStart={command}
Restart=on-failure
RestartSec=8
TimeoutStopSec=90
LimitNOFILE=65536

[Install]
WantedBy=multi-user.target
""")


def configure():
    if NODE not in HOSTS:
        raise ValueError(f"未知集群节点 {NODE}")
    if subprocess.run(["id", "-u", "jobatlas"], capture_output=True).returncode:
        subprocess.run(["useradd", "--system", "--create-home", "--home-dir", BASE,
                        "--shell", "/bin/bash", "--user-group", "jobatlas"], check=True)
    for directory in [BASE, "/var/log/job-atlas", BASE+"/tmp", BASE+"/yarn-local", BASE+"/yarn-logs"]:
        subprocess.run(["install", "-d", "-o", "jobatlas", "-g", "jobatlas", directory], check=True)
    # 三台主机统一按内网地址解析，保留原有的其他 hosts 记录。
    lines = [line for line in Path("/etc/hosts").read_text().splitlines()
             if not set(line.split("#")[0].split()[1:]).intersection(HOSTS)]
    write("/etc/hosts", "\n".join(lines + [f"{ip} {host}" for host, ip in HOSTS.items()]) + "\n")
    write("/etc/cloud/cloud.cfg.d/99-job-atlas-hosts.cfg", "manage_etc_hosts: false\n")
    env = dict(JAVA_HOME=JAVA, HADOOP_HOME=H, HADOOP_COMMON_HOME=H, HADOOP_HDFS_HOME=H,
               HADOOP_MAPRED_HOME=H, HADOOP_YARN_HOME=H, HADOOP_CONF_DIR=str(CONF), YARN_CONF_DIR=str(CONF),
               HADOOP_HEAPSIZE_MAX="512", HADOOP_LOG_DIR="/var/log/job-atlas", YARN_LOG_DIR="/var/log/job-atlas",
               SPARK_HOME=S, SPARK_DAEMON_MEMORY="512m", PYSPARK_PYTHON=VENV)
    write("/etc/job-atlas.env", "".join(f"{k}={v}\n" for k,v in env.items()))
    write("/etc/profile.d/bigdata-course.sh", "set -a\n. /etc/job-atlas.env\nset +a\n"
          'export PATH="$HADOOP_HOME/bin:$SPARK_HOME/bin:$PATH"\n')
    settings("core", {"fs.defaultFS":"hdfs://master:8020", "hadoop.tmp.dir":BASE+"/tmp"})
    settings("hdfs", {"dfs.replication":2, "dfs.namenode.name.dir":"file://"+BASE+"/name",
                      "dfs.datanode.data.dir":"file://"+BASE+"/data",
                      "dfs.namenode.checkpoint.dir":"file://"+BASE+"/checkpoint",
                      "dfs.namenode.http-address":"master:9870", "dfs.namenode.secondary.http-address":"master:9868"})
    settings("yarn", {"yarn.resourcemanager.hostname":"master", "yarn.nodemanager.aux-services":"mapreduce_shuffle",
        "yarn.nodemanager.resource.memory-mb":5120, "yarn.nodemanager.resource.cpu-vcores":3,
        "yarn.scheduler.minimum-allocation-mb":512, "yarn.scheduler.maximum-allocation-mb":5120,
        "yarn.scheduler.maximum-allocation-vcores":3, "yarn.nodemanager.vmem-check-enabled":"false",
        "yarn.nodemanager.local-dirs":BASE+"/yarn-local", "yarn.nodemanager.log-dirs":BASE+"/yarn-logs",
        "yarn.log-aggregation-enable":"true", "yarn.nodemanager.remote-app-log-dir":"/job-atlas/yarn-logs",
        "yarn.nodemanager.env-whitelist":"JAVA_HOME,HADOOP_HOME,HADOOP_COMMON_HOME,HADOOP_HDFS_HOME,HADOOP_CONF_DIR,HADOOP_YARN_HOME,HADOOP_MAPRED_HOME,PATH,LANG,LC_ALL"})
    settings("mapred", {"mapreduce.framework.name":"yarn",
        "mapreduce.application.classpath":H+"/share/hadoop/mapreduce/*,"+H+"/share/hadoop/mapreduce/lib/*",
        "yarn.app.mapreduce.am.resource.mb":1024, "yarn.app.mapreduce.am.command-opts":"-Xmx640m",
        "mapreduce.map.memory.mb":1024,"mapreduce.map.java.opts":"-Xmx640m",
        "mapreduce.reduce.memory.mb":1024,"mapreduce.reduce.java.opts":"-Xmx640m"})
    write(CONF/"workers", "\n".join(WORKERS)+"\n")
    write(Path(S,"conf/spark-defaults.conf"), f"""spark.master yarn
spark.submit.deployMode cluster
spark.dynamicAllocation.enabled false
spark.executor.instances 2
spark.executor.cores 2
spark.executor.memory 2g
spark.executor.memoryOverhead 1g
spark.driver.memory 1g
spark.driver.memoryOverhead 512m
spark.pyspark.python {VENV}
spark.eventLog.enabled true
spark.eventLog.dir hdfs://master:8020/job-atlas/spark-events
spark.history.fs.logDirectory hdfs://master:8020/job-atlas/spark-events
spark.yarn.archive hdfs://master:8020/job-atlas/lib/spark-4.1.2-jars.zip
""")
    if NODE == "master":
        # 公网映射到 master，集群协议端口仅允许本机和两个 worker 访问。
        write("/etc/job-atlas-ports.nft", """table inet job_atlas {
 chain input {
  type filter hook input priority -5; policy accept;
  iifname "lo" accept
  ip saddr { 192.168.0.153, 192.168.0.164, 192.168.0.173 } accept
  tcp dport { 8020, 8030-8033, 8088, 9868, 9870, 18080 } drop
 }
}
""")
        write(UNIT/"job-atlas-ports.service", """[Unit]
Description=Job Atlas cluster port access
Before=job-atlas-namenode.service job-atlas-resourcemanager.service
[Service]
Type=oneshot
ExecStart=/usr/sbin/nft -f /etc/job-atlas-ports.nft
RemainAfterExit=yes
""")
        service("namenode", H+"/bin/hdfs namenode")
        service("checkpoint", H+"/bin/hdfs secondarynamenode")
        service("resourcemanager", H+"/bin/yarn resourcemanager")
        service("history", S+"/bin/spark-class org.apache.spark.deploy.history.HistoryServer")
    else:
        service("datanode", H+"/bin/hdfs datanode")
        service("nodemanager", H+"/bin/yarn nodemanager")
    subprocess.run(["systemctl", "daemon-reload"], check=True)


if __name__ == "__main__":
    configure()

