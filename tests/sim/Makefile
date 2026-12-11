CC ?= gcc
CFLAGS = -std=c99 -Wall -Wextra -Werror -pedantic -I../../sim -I../../driver -I.

SIM_SRCS = ../../sim/sja1000.c ../../sim/can_bus.c ../../sim/trace.c ../../sim/metrics.c ../../sim/wire.c

TARGETS = test_sja1000_sim test_sim_driver_integration sim_demo

all: $(TARGETS)

test_sja1000_sim: test_sja1000_sim.c $(SIM_SRCS)
	$(CC) $(CFLAGS) -o $@ $^

test_sim_driver_integration: test_sim_driver_integration.c $(SIM_SRCS) ../../driver/can_tx_core.c ../../driver/frame_pool.c ../../driver/queue.c
	$(CC) $(CFLAGS) -o $@ $^

sim_demo: sim_demo.c $(SIM_SRCS)
	$(CC) $(CFLAGS) -o $@ $^

test: all
	./test_sja1000_sim
	./test_sim_driver_integration

clean:
	rm -f $(TARGETS) *.exe *.o
