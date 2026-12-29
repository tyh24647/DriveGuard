CXX = xcrun clang++
FLAGS = -std=c++20 -Wall -Wextra -Wpedantic -Werror
.PHONY: test sanitize
driveguard: main.cpp guard.hpp
	$(CXX) $(FLAGS) -O2 main.cpp -o $@
test: driveguard
	./driveguard --test
sanitize:
	$(CXX) $(FLAGS) -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all main.cpp -o ./driveguard-sanitized
	./driveguard-sanitized --test
	$(CXX) $(FLAGS) -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all events.cpp -o events-sanitized
	./events-sanitized
	$(CXX) $(FLAGS) -O1 -g -fsanitize=address,undefined -fno-sanitize-recover=all policy.cpp -o policy-sanitized
	./policy-sanitized

HEADERS = $(shell xcrun --sdk macosx --show-sdk-path)/System/Library/Frameworks/Kernel.framework/Headers
.PHONY: probe
probe:
	$(CXX) -arch arm64e -std=c++17 -mkernel -fno-rtti -fno-exceptions -DKERNEL -DKERNEL_EXTENSION -nostdinc++ -isystem "$(HEADERS)" -O2 -c KernelProbe.cpp -o KernelProbe.o

events: events.cpp Lifecycle.hpp guard.hpp
	$(CXX) $(FLAGS) -O2 events.cpp -o events
.PHONY: verify
verify: probe test events
	./events

.PHONY: lab unit
lab:
	python3 -Bu lab.py
unit:
	python3 -B -m unittest -v test_bridge

.PHONY: writes write-lab check
writes:
	python3 -B -m unittest -v test_journal
write-lab:
	python3 -Bu write_lab.py
check: unit writes sessions verify replay

.PHONY: replay
replay: policy.cpp Replay.hpp
	$(CXX) $(FLAGS) -O2 policy.cpp -o policy
	./policy

.PHONY: sessions integrated mac-check
sessions:
	python3 -B -m unittest -v test_session
integrated:
	python3 -Bu integrated_lab.py
mac-check:
	bash Mac/test-host.sh
