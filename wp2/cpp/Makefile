# Standalone C++20 build, standard library only. Release flags for benchmarking.
#   make            -> build/wp2cpp, build/tests
#   make test       -> run unit tests
#   make sanitize   -> tests with AddressSanitizer + UBSan (-O1)
CXX ?= g++
CXXFLAGS ?= -std=c++20 -O3 -DNDEBUG -Wall -Wextra
# Add -march=native for local benchmarks only (binary then runs only on this CPU type).
HEADERS := spatial_index.hpp replayer.hpp vbb_io.hpp
BUILD := build

all: $(BUILD)/wp2cpp $(BUILD)/tests

$(BUILD)/wp2cpp: main.cpp $(HEADERS) | $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ main.cpp

$(BUILD)/tests: tests.cpp $(HEADERS) | $(BUILD)
	$(CXX) $(CXXFLAGS) -o $@ tests.cpp

$(BUILD)/tests-sanitize: tests.cpp $(HEADERS) | $(BUILD)
	$(CXX) -std=c++20 -O1 -g -fsanitize=address,undefined -fno-omit-frame-pointer -Wall -Wextra -o $@ tests.cpp

$(BUILD):
	mkdir -p $(BUILD)

test: $(BUILD)/tests
	./$(BUILD)/tests

sanitize: $(BUILD)/tests-sanitize
	./$(BUILD)/tests-sanitize

clean:
	rm -rf $(BUILD)

.PHONY: all test sanitize clean
