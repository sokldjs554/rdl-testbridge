# FIFO 동기 리셋

Synchronous reset takes priority over push and pop on the rising clock edge. It clears count, pointers, and output to zero. The FIFO reports empty after reset.
동기 리셋은 상승 에지에서 읽기와 쓰기 요청보다 우선한다. 점유 수, 포인터와 출력을 0으로 초기화하며 FIFO는 빈 상태가 된다.

After reset, a new write and subsequent read must return the newly written byte. No previously queued byte should appear at the output after the reset.
초기화 후 새 바이트를 쓰고 읽으면 그 새 바이트가 나와야 한다. 초기화 전에 남은 데이터는 읽기 결과에 나타나면 안 된다.

Source: rtl/sync_fifo.sv (rst), rtl/tb_fifo.sv (reset).
