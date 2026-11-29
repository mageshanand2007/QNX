#ifndef SJA1000_HAL_H
#define SJA1000_HAL_H

#include <stdint.h>
#include <stdbool.h>

/**
 * @brief Function pointer for reading an SJA1000 8-bit register.
 * @param user_ctx Opaque pointer to target context (e.g. QEMU device state or MMIO base).
 * @param reg_offset SJA1000 register address (0x00 - 0x1F in PeliCAN mode).
 * @return 8-bit register value.
 */
typedef uint8_t (*sja1000_read_fn)(void *user_ctx, uint8_t reg_offset);

/**
 * @brief Function pointer for writing an SJA1000 8-bit register.
 * @param user_ctx Opaque pointer to target context.
 * @param reg_offset SJA1000 register address (0x00 - 0x1F in PeliCAN mode).
 * @param val 8-bit value to write.
 */
typedef void (*sja1000_write_fn)(void *user_ctx, uint8_t reg_offset, uint8_t val);

/**
 * @brief Hardware Abstraction Layer descriptor passed to driver core.
 */
typedef struct sja1000_hal {
    void            *user_ctx;
    sja1000_read_fn  read_reg;
    sja1000_write_fn write_reg;
} sja1000_hal_t;

/* ========================================================================= */
/* SJA1000 PeliCAN Register Addresses                                        */
/* ========================================================================= */
#define SJA1000_REG_MOD        0x00u  /**< Mode Register */
#define SJA1000_REG_CMR        0x01u  /**< Command Register */
#define SJA1000_REG_SR         0x02u  /**< Status Register */
#define SJA1000_REG_IR         0x03u  /**< Interrupt Register */
#define SJA1000_REG_IER        0x04u  /**< Interrupt Enable Register */
#define SJA1000_REG_BTR0       0x06u  /**< Bus Timing Register 0 */
#define SJA1000_REG_BTR1       0x07u  /**< Bus Timing Register 1 */
#define SJA1000_REG_OCR        0x08u  /**< Output Control Register */
#define SJA1000_REG_ALC        0x0Bu  /**< Arbitration Lost Capture */
#define SJA1000_REG_ECC        0x0Cu  /**< Error Code Capture */
#define SJA1000_REG_EWLR       0x0Du  /**< Error Warning Limit Register */
#define SJA1000_REG_RXERR      0x0Eu  /**< RX Error Counter */
#define SJA1000_REG_TXERR      0x0Fu  /**< TX Error Counter */
#define SJA1000_REG_TXB_BASE   0x10u  /**< Transmit Buffer Window Base (0x10 - 0x1C) */

/* ========================================================================= */
/* SJA1000 Register Bitfields                                                */
/* ========================================================================= */

/* Mode Register (MOD) */
#define SJA1000_MOD_RM         (1u << 0)  /**< Reset Mode */
#define SJA1000_MOD_LOM        (1u << 1)  /**< Listen Only Mode */
#define SJA1000_MOD_STM        (1u << 2)  /**< Self Test Mode */
#define SJA1000_MOD_AFM        (1u << 3)  /**< Acceptance Filter Mode */

/* Command Register (CMR) */
#define SJA1000_CMR_TR         (1u << 0)  /**< Transmission Request */
#define SJA1000_CMR_AT         (1u << 1)  /**< Abort Transmission */
#define SJA1000_CMR_RRB        (1u << 2)  /**< Release Receive Buffer */
#define SJA1000_CMR_CDO        (1u << 3)  /**< Clear Data Overrun */
#define SJA1000_CMR_SRR        (1u << 4)  /**< Self Reception Request */

/* Status Register (SR) */
#define SJA1000_SR_RBS         (1u << 0)  /**< Receive Buffer Status */
#define SJA1000_SR_DOS         (1u << 1)  /**< Data Overrun Status */
#define SJA1000_SR_TBS         (1u << 2)  /**< Transmit Buffer Status (1=Released, 0=Locked) */
#define SJA1000_SR_TCS         (1u << 3)  /**< Transmission Complete Status (1=Complete) */
#define SJA1000_SR_RS          (1u << 4)  /**< Receive Status */
#define SJA1000_SR_TS          (1u << 5)  /**< Transmit Status */
#define SJA1000_SR_ES          (1u << 6)  /**< Error Status */
#define SJA1000_SR_BS          (1u << 7)  /**< Bus Status (1=Bus Off) */

/* Interrupt Register (IR) / Interrupt Enable Register (IER) */
#define SJA1000_IR_RI          (1u << 0)  /**< Receive Interrupt */
#define SJA1000_IR_TI          (1u << 1)  /**< Transmit Interrupt (TBS becomes 1) */
#define SJA1000_IR_EI          (1u << 2)  /**< Error Warning Interrupt */
#define SJA1000_IR_DOI         (1u << 3)  /**< Data Overrun Interrupt */
#define SJA1000_IR_WUI         (1u << 4)  /**< Wake-Up Interrupt */
#define SJA1000_IR_EPI         (1u << 5)  /**< Error Passive Interrupt */
#define SJA1000_IR_ALI         (1u << 6)  /**< Arbitration Lost Interrupt */
#define SJA1000_IR_BEI         (1u << 7)  /**< Bus Error Interrupt */

/* Frame Info byte bitmasks in TXB_BASE (0x10) */
#define SJA1000_FRAME_INFO_EFF (1u << 7)  /**< Extended Frame Format */
#define SJA1000_FRAME_INFO_RTR (1u << 6)  /**< Remote Transmission Request */
#define SJA1000_FRAME_INFO_DLC_MASK 0x0Fu /**< DLC bitmask */

#endif /* SJA1000_HAL_H */
