"""Запуск трёх независимых процессов. Ctrl+C останавливает весь кластер."""

import argparse
from pathlib import Path
import subprocess
import sys
import time


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--base-port", type=int, default=8101)
    parser.add_argument("--data-dir", default="data")
    args = parser.parse_args()
    processes = []
    try:
        for index, node in enumerate("ABC"):
            port = args.base_port + index
            command = [sys.executable, "-m", "crdtboard.server", "--node", node,
                       "--port", str(port), "--db", str(Path(args.data_dir).resolve() / f"{node}.sqlite3")]
            for other in range(3):
                if other != index:
                    command += ["--peer", f"http://127.0.0.1:{args.base_port + other}"]
            processes.append(subprocess.Popen(command, cwd=Path(__file__).parent))
        while all(process.poll() is None for process in processes):
            time.sleep(0.5)
        raise SystemExit("Один из узлов завершился. Проверьте, свободны ли порты.")
    except KeyboardInterrupt:
        print("\nОстановка кластера. Данные сохранены в SQLite.")
    finally:
        for process in processes:
            if process.poll() is None:
                process.terminate()
        for process in processes:
            process.wait()


if __name__ == "__main__":
    main()
