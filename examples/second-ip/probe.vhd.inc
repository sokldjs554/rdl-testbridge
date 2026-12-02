        -- Local case hook in VestaRV's stim_proc, immediately after its normal reset.
        if bridge_value >= -1 then
            if bridge_value >= 0 then
                evt_mon_reset;
                -- Submit exactly one MMIO write. FLTEN=1 on that same write.
                -- No second write can unintentionally trigger the stale polarity mutant.
                rdw := pwm_mk_cr('0', '0', '0', '0', '0', '1', '0', "0000");
                if bridge_value = 1 then
                    rdw(PWM_CR_FLTTRIG) := '1';
                end if;
                bus_write(clk, pbus, PWM_SLOT_CR, rdw);
                wait_edges(8);
            end if;
            bus_read(clk, pbus, rdata_out, PWM_SLOT_SR, rdw);
            report "BRIDGE FLTF=" & std_logic'image(to_X01(rdw(PWM_SR_FLTF)))
                 & " pulses=" & integer'image(evt_fault_starts)
                 & " high_cycles=" & integer'image(evt_fault_highs);
            stop;
            wait;
        end if;
