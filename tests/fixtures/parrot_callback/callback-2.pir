# Boost Software License 1.0. Native Parrot embedding regression only.
.sub main :main
 $P0 = compreg 'cmotive-callback-test'
 $P1 = new ['Hash']
 $P0($P1)
 $I0 = $P1['value']
 if $I0 == 42 goto correct
 die 'callback result mismatch'
 correct:
 die 'expected callback exception'
.end
