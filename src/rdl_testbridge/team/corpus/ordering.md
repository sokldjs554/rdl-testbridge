# FIFO 데이터 순서와 포인터 순환

Accepted bytes leave in first-in, first-out order, including across write-pointer wraparound. Interleaved push and pop must preserve the sequence seen by the reader.
쓰기 포인터가 마지막 주소에서 처음 주소로 돌아와도 수락한 바이트는 입력 순서대로 나온다. 중간에 읽기와 쓰기를 교대로 실행해도 출력 순서를 유지한다.

The ordering test uses distinguishable bytes and a shift-queue scoreboard independent of the DUT pointers. The reader receives the oldest accepted byte at each successful pop.
순서 검사는 서로 다른 바이트와 DUT 포인터에 의존하지 않는 큐를 사용해, 읽기를 수락할 때 가장 오래된 바이트가 나오는지 대조한다.

Source: rtl/sync_fifo.sv (rd_ptr, wr_ptr), rtl/tb_fifo.sv (ordering).
