import json
import requests
import time
import argparse
import sys
import select


def load_json_file(file_path):
    with open(file_path, "r", encoding="utf-8") as file:
        return json.load(file)


def pause_func(timeout):
    def non_blocking_input(prompt, timeout):
        sys.stdout.write(prompt)
        sys.stdout.flush()
        ready, _, _ = select.select([sys.stdin], [], [], timeout)
        if ready:
            return sys.stdin.readline().rstrip("\n")
        else:
            return None

    user_input = non_blocking_input(f"Enter 1 to pause (waiting for {timeout}s): ", timeout=timeout)

    if user_input == "1":
        while True:
            user_input = input("Enter 1 to resume: ")
            if user_input == "1":
                print("Resumed")
                break
            else:
                print("Invalid input. Please enter 1 to resume.")
    else:
        pass

    return


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Fake dms")
    parser.add_argument("--debug", action="store_true", default=False, help="enable debug mode")
    parser.add_argument(
        "--case",
        choices=("aunps", "zif"),
        default="zif",
        help="simulation case to run (default: zif)",
    )
    args = parser.parse_args()

    json_file_path = f"./dms_link/{args.case}.json"

    post_url = "http://127.0.0.1:5061/scheduling_test"

    while True:
        try:
            response = requests.post(post_url, json=load_json_file(json_file_path))
            print(f"\nReceive Response: {response}, {response.text}")
        except Exception as e:
            print("Error:", e)

        if args.debug:
            pause_func(timeout=2)
        else:
            time.sleep(2)
