CC ?= gcc
CFLAGS = -std=c99 -Wall -Wextra -Werror -pedantic -I../../sim -I../../driver -I.

TARGETS = test_sja1000_sim test_sim_driver_integration

all: $(TARGETS)

test_sja1000_sim: test_sja1000_sim.c ../../sim/sja1000.c ../../sim/can_bus.c ../../sim/trace.c
	$(CC) $(CFLAGS) -o $@ $^

test_sim_driver_integration: test_sim_driver_integration.c ../../sim/sja1000.c ../../sim/can_bus.c ../../sim/trace.c ../../driver/can_tx_core.c ../../driver/frame_pool.c ../../driver/queue.c
	$(CC) $(CFLAGS) -o $@ $^

test: all
	./test_sja1000_sim
	./test_sim_driver_integration

clean:
	rm -f $(TARGETS) *.exe *.o
