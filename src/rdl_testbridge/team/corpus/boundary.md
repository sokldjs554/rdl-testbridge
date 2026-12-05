# FIFO 경계와 점유 수

At full occupancy, a simultaneous pop and push returns the oldest byte and accepts the new byte. The occupancy stays at four. A push alone at full occupancy is rejected.
네 칸이 가득 찬 상태에서 동시에 읽고 쓰면 가장 오래된 바이트가 나오고 새 바이트가 들어가며 점유 수는 4를 유지한다. 가득 찼을 때 쓰기만 요청하면 거부한다.

At empty, pop holds the previous output. An empty simultaneous push and pop accepts only the push and leaves occupancy at one.
빈 상태에서 읽으면 출력은 그대로다. 빈 FIFO에서 읽기와 쓰기를 동시에 요청하면 쓰기만 수락하며 점유 수는 1이 된다.

Source: rtl/sync_fifo.sv (take_push, take_pop, count), rtl/tb_fifo.sv (boundary).
