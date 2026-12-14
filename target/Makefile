# Build the QNX 8.0 side of kevlens: the exporter, the capture runner and the
# scenario programs.
#
#   source ~/qnx800/qnxsdp-env.sh
#   make -C target                 # x86_64 (QEMU)
#   make -C target ARCH=aarch64le  # Raspberry Pi 5
#
# Outputs go to target/build/<arch>/.

ARCH ?= x86_64
ifeq ($(ARCH),x86_64)
  QCC_TARGET := gcc_ntox86_64
else ifeq ($(ARCH),aarch64le)
  QCC_TARGET := gcc_ntoaarch64le
else
  $(error ARCH must be x86_64 or aarch64le)
endif

ifndef QNX_TARGET
  $(error QNX_TARGET is not set. Run: source ~/qnx800/qnxsdp-env.sh)
endif

CC      := qcc -V$(QCC_TARGET)
CFLAGS  ?= -O2 -g
CFLAGS  += -std=gnu11 -Wall -Wextra -Werror -Iinclude
OUT     := build/$(ARCH)

SCENARIOS := 01-healthy-loop/healthy_loop 02-overload/overload 03-preemption/preemption 04-priority-inversion/prio_inversion 05-message-chain/msg_chain 06-stress/stress 08-timer-resolution/hr_loop 09-priority-ceiling/ceiling
SCENARIO_BINS := $(addprefix $(OUT)/,$(notdir $(SCENARIOS)))

all: $(OUT)/kevlens-export $(OUT)/kevlens-capture $(SCENARIO_BINS) $(OUT)/overhead $(OUT)/overhead-off $(OUT)/quickstart

# The program in the README's quick start.
$(OUT)/quickstart: example/quickstart.c include/kevlens.h | $(OUT)
	$(CC) $(CFLAGS) -o $@ $<

# Cost of the kevlens.h calls (tools/overhead.sh): instrumented, and compiled out.
$(OUT)/overhead: bench/overhead.c include/kevlens.h | $(OUT)
	$(CC) $(CFLAGS) -o $@ $<

$(OUT)/overhead-off: bench/overhead.c include/kevlens.h | $(OUT)
	$(CC) $(CFLAGS) -DKEVLENS_DISABLE -o $@ $<

$(OUT)/kevlens-capture: capture/kevlens-capture | $(OUT)
	cp $< $@ && chmod +x $@

$(OUT):
	mkdir -p $@

$(OUT)/kl_names.h: export/gen-names.sh | $(OUT)
	sh export/gen-names.sh $@

# Static link against libtraceparser.a: the QNX image does not ship the shared
# library, and this avoids copying QNX libraries onto the target.
$(OUT)/kevlens-export: export/kevlens-export.c include/kevlens.h $(OUT)/kl_names.h | $(OUT)
	$(CC) $(CFLAGS) -I$(OUT) -o $@ $< -Bstatic -ltraceparser -Bdynamic

$(OUT)/%: ../scenarios/*/%.c include/kevlens.h ../scenarios/common/periodic.h | $(OUT)
	$(CC) $(CFLAGS) -o $@ $<

clean:
	rm -rf build

.PHONY: all clean
