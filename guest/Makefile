# QNX SDP 8.0 x86_64 Cross-Compilation Makefile
# Requires QNX environment sourced (qnxsdp-env.bat or qnxsdp-env.sh)

QCC       := qcc
TARGET    := -Vgcc_ntox86_64
CORE_CFLAGS := $(TARGET) -std=c99 -Wall -Wextra -Werror -pedantic -O2 -g -I../driver
QNX_CFLAGS  := $(TARGET) -std=c99 -D_QNX_SOURCE -Wall -Wextra -Werror -pedantic -O2 -g -I../driver

OUT_DIR   := ../build/qnx
CORE_SRCS := ../driver/frame_pool.c ../driver/queue.c ../driver/can_tx_core.c
CORE_OBJS := $(OUT_DIR)/frame_pool.o $(OUT_DIR)/queue.o $(OUT_DIR)/can_tx_core.o

DRV_BIN   := $(OUT_DIR)/dev-can-sja1000
WLD_BIN   := $(OUT_DIR)/can-bench-workload
IFS_IMG   := $(OUT_DIR)/qnx-can.ifs
MOM_IFS   := $(OUT_DIR)/qnx-can-momentics.ifs

.PHONY: all ifs momentics clean

all: $(DRV_BIN) $(WLD_BIN)

ifs: $(IFS_IMG)

momentics: $(MOM_IFS)

$(OUT_DIR):
	mkdir -p $(OUT_DIR)

$(OUT_DIR)/frame_pool.o: ../driver/frame_pool.c | $(OUT_DIR)
	$(QCC) $(CORE_CFLAGS) -c $< -o $@

$(OUT_DIR)/queue.o: ../driver/queue.c | $(OUT_DIR)
	$(QCC) $(CORE_CFLAGS) -c $< -o $@

$(OUT_DIR)/can_tx_core.o: ../driver/can_tx_core.c | $(OUT_DIR)
	$(QCC) $(CORE_CFLAGS) -c $< -o $@

$(DRV_BIN): qnx/qnx_sja1000_driver.c $(CORE_OBJS) | $(OUT_DIR)
	$(QCC) $(QNX_CFLAGS) $< $(CORE_OBJS) -lcan -lslog2 -lsecpol -lpci -o $@

$(WLD_BIN): workload/can_bench_workload.c | $(OUT_DIR)
	$(QCC) $(QNX_CFLAGS) $< -o $@

$(IFS_IMG): qnx-can.build $(DRV_BIN) $(WLD_BIN)
	mkifs -r $(QNX_TARGET)/x86_64 qnx-can.build $@

$(MOM_IFS): qnx-can-momentics.build $(DRV_BIN) $(WLD_BIN)
	mkifs -r $(QNX_TARGET)/x86_64 qnx-can-momentics.build $@

clean:
	rm -rf $(OUT_DIR) *.sym
