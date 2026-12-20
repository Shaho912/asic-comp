; UART TX 8N1 on uo[0]: sends 0x55 ('U') forever, ~10 bit-times idle between bytes.
.equ P 434            ; 50 MHz / 115200 baud
      SETI r0, 0
      SETI r3, 1
      OUT  p0, r3        ; idle high
top:  SETI r1, 0x55
      SETI r2, 8
      OUT  p0, r0        ; start bit
      DELAY P-1
loop: OUT  p0, r1
      DELAY P-5
      SHR  r1
      ADDI r2, -1
      BNZ  r2, loop
      NOP
      OUT  p0, r3        ; stop bit, then idle
      DELAY 10*P
      JMP  top
