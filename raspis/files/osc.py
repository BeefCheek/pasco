import argparse
import serial
from pythonosc.udp_client import SimpleUDPClient

parser = argparse.ArgumentParser(description="Launch OSC Proxy.")
parser.add_argument("-d", "--device", type=str, required=True, help="Serial device to read from.")
parser.add_argument("-p", "--path", type=str, required=True, help="Output sensor number")
parser.add_argument("-t", "--threshold", type=int, default=100, help="Sensor threshold (default 100)")
parser.add_argument("-n", "--nsensors", type=int, required=True, help="Input sensors count")
parser.add_argument("-v", "--verbose", action="store_true")
args = parser.parse_args()

client = SimpleUDPClient("127.0.0.1", 1234)
sensor = "/rnbo/inst/0/messages/in/" + args.path

with serial.Serial(args.device, 115200) as ser:
    while True:
        line = ser.readline()
        try:
            values = [int(v) for v in line.decode().split()[:args.nsensors]]
        except (UnicodeDecodeError, ValueError):
            # Log lines from the board ("[stuck] key 3", "calibrating...") or noise.
            if args.verbose:
                print("skipped line:", line)
            continue
        if len(values) < args.nsensors:
            # A short row would shift the sensors: drop it rather than send it.
            if args.verbose:
                print("short line:", line)
            continue
        ovalues = [1 if v > args.threshold else 0 for v in values]
        if args.verbose and (sum(ovalues) > 0):
            print(values)
        client.send_message(sensor, ovalues)
