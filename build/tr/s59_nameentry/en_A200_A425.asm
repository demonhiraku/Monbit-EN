$A200  38              sec
$A201  01e0            ora   (0xe0, x)
$A203  d098            bne   0xa19d
$A205  38              sec
$A206  d5f0            cmp   0xf0, x
$A208  36e0            rol   0xe0, x
$A20A  02              sxy
$A20B  e0b0            cpx   #0xb0
$A20D  016c            ora   (0x6c, x)
$A20F  0050            brk   0x50
$A211  000c            brk   0x0c
$A213  12a2            ora   (0xa2)
$A215  0500            ora   0x00
$A217  0401            tsb   0x01
$A219  071e            rmb0  0x1e
$A21B  0400            tsb   0x00
$A21D  071e            rmb0  0x1e
$A21F  0c17a2          tsb   0xa217
$A222  0133            ora   (0x33, x)
$A224  0072            brk   0x72
$A226  000c            brk   0x0c
$A228  27a2            rmb2  0xa2
$A22A  0500            ora   0x00
$A22C  0402            tsb   0x02
$A22E  0c2ea2          tsb   0xa22e
$A231  016c            ora   (0x6c, x)
$A233  0050            brk   0x50
$A235  000c            brk   0x0c
$A237  36a2            rol   0xa2, x
$A239  0511            ora   0x11
$A23B  0403            tsb   0x03
$A23D  071e            rmb0  0x1e
$A23F  0400            tsb   0x00
$A241  071e            rmb0  0x1e
$A243  0c3ba2          tsb   0xa23b
$A246  0133            ora   (0x33, x)
$A248  0072            brk   0x72
$A24A  000c            brk   0x0c
$A24C  4b              nop
$A24D  a205            ldx   #0x05
$A24F  1104            ora   (0x04), y
$A251  040c            tsb   0x0c
$A253  52a2            eor   (0xa2)
$A255  c2              cly
$A256  a9b0            lda   #0xb0
$A258  85f8            sta   0xf8
$A25A  a936            lda   #0x36
$A25C  85f9            sta   0xf9
$A25E  2000a5          jsr   0xa500
$A261  f008            beq   0xa26b
$A263  a9ba            lda   #0xba
$A265  85f8            sta   0xf8
$A267  a936            lda   #0x36
$A269  85f9            sta   0xf9
$A26B  a91a            lda   #0x1a
$A26D  91f8            sta   (0xf8), y
$A26F  c8              iny
$A270  c006            cpy   #0x06
$A272  d0f7            bne   0xa26b
$A274  a9ff            lda   #0xff
$A276  91f8            sta   (0xf8), y
$A278  60              rts
$A279  c2              cly
$A27A  a9b0            lda   #0xb0
$A27C  85f8            sta   0xf8
$A27E  a936            lda   #0x36
$A280  85f9            sta   0xf9
$A282  adab20          lda   0x20ab
$A285  f008            beq   0xa28f
$A287  a9ba            lda   #0xba
$A289  85f8            sta   0xf8
$A28B  a936            lda   #0x36
$A28D  85f9            sta   0xf9
$A28F  b1f8            lda   (0xf8), y
$A291  c91a            cmp   #0x1a
$A293  d00b            bne   0xa2a0
$A295  c8              iny
$A296  c006            cpy   #0x06
$A298  d0f5            bne   0xa28f
$A29A  a901            lda   #0x01
$A29C  8d9b38          sta   0x389b
$A29F  60              rts
$A2A0  62              cla
$A2A1  8d9b38          sta   0x389b
$A2A4  60              rts
$A2A5  2010a5          jsr   0xa510
$A2A8  0a              asl   a
$A2A9  a8              tay
$A2AA  b9f0a4          lda   0xa4f0, y
$A2AD  8d9438          sta   0x3894
$A2B0  9c9538          stz   0x3895
$A2B3  b9f1a4          lda   0xa4f1, y
$A2B6  8d9638          sta   0x3896
$A2B9  9c9738          stz   0x3897
$A2BC  60              rts
$A2BD  6c507c          jmp   (0x7c50)
$A2C0  508c            bvc   0xa24e
$A2C2  509c            bvc   0xa260
$A2C4  50a9            bvc   0xa26f
$A2C6  8085            bra   0xa24d
$A2C8  fea9f0          inc   0xf0a9, x
$A2CB  85ff            sta   0xff
$A2CD  a9b0            lda   #0xb0
$A2CF  85f8            sta   0xf8
$A2D1  a936            lda   #0x36
$A2D3  85f9            sta   0xf9
$A2D5  adab20          lda   0x20ab
$A2D8  f008            beq   0xa2e2
$A2DA  a9ba            lda   #0xba
$A2DC  85f8            sta   0xf8
$A2DE  a936            lda   #0x36
$A2E0  85f9            sta   0xf9
$A2E2  ac9a38          ldy   0x389a
$A2E5  adca39          lda   0x39ca
$A2E8  91f8            sta   (0xf8), y
$A2EA  18              clc
$A2EB  65fe            adc   0xfe
$A2ED  85fe            sta   0xfe
$A2EF  62              cla
$A2F0  65ff            adc   0xff
$A2F2  85ff            sta   0xff
$A2F4  64fc            stz   0xfc
$A2F6  64fd            stz   0xfd
$A2F8  98              tya
$A2F9  0a              asl   a
$A2FA  a8              tay
$A2FB  b9e1a4          lda   0xa4e1, y
$A2FE  0a              asl   a
$A2FF  26fd            rol   0xfd
$A301  0a              asl   a
$A302  26fd            rol   0xfd
$A304  0a              asl   a
$A305  26fd            rol   0xfd
$A307  0a              asl   a
$A308  26fd            rol   0xfd
$A30A  0a              asl   a
$A30B  26fd            rol   0xfd
$A30D  0a              asl   a
$A30E  26fd            rol   0xfd
$A310  85fc            sta   0xfc
$A312  b9e0a4          lda   0xa4e0, y
$A315  18              clc
$A316  65fc            adc   0xfc
$A318  85fc            sta   0xfc
$A31A  62              cla
$A31B  65fd            adc   0xfd
$A31D  85fd            sta   0xfd
$A31F  a5fc            lda   0xfc
$A321  a6fd            ldx   0xfd
$A323  20aee0          jsr   0xe0ae
$A326  a5fe            lda   0xfe
$A328  8d0200          sta   0x0002
$A32B  a5ff            lda   0xff
$A32D  8d0300          sta   0x0003
$A330  60              rts
$A331  0d080f          ora   0x0f08
$A334  08              php
$A335  1108            ora   (0x08), y
$A337  1308            st1   #08
$A339  ad9338          lda   0x3893
$A33C  85f8            sta   0xf8
$A33E  a90f            lda   #0x0f
$A340  85fa            sta   0xfa
$A342  20bde0          jsr   0xe0bd
$A345  a5fc            lda   0xfc
$A347  18              clc
$A348  6d9238          adc   0x3892
$A34B  a8              tay
$A34C  b9b6a3          lda   0xa3b6, y
$A34F  8dca39          sta   0x39ca
$A352  b95ca3          lda   0xa35c, y
$A355  8d9938          sta   0x3899
$A358  2010a4          jsr   0xa410
$A35B  60              rts
$A35C  0001            brk   0x01
$A35E  02              sxy
$A35F  0304            st0   #04
$A361  0506            ora   0x06
$A363  0708            rmb0  0x08
$A365  090a            ora   #0x0a
$A367  0b              nop
$A368  0c0d0e          tsb   0x0e0d
$A36B  0f1011          bbr0  0x10, 0xa37f
$A36E  1213            ora   (0x13)
$A370  1415            trb   0x15
$A372  1617            asl   0x17, x
$A374  18              clc
$A375  191a1b          ora   0x1b1a, y
$A378  1c1d1e          trb   0x1e1d
$A37B  1f2021          bbr1  0x20, 0xa39f
$A37E  22              sax
$A37F  2324            st2   #24
$A381  2526            and   0x26
$A383  2728            rmb2  0x28
$A385  292a            and   #0x2a
$A387  2b              nop
$A388  2c2d2e          bit   0x2e2d
$A38B  2f3031          bbr2  0x30, 0xa3bf
$A38E  3233            and   (0x33)
$A390  3435            bit   0x35, x
$A392  3637            rol   0x37, x
$A394  38              sec
$A395  393a3b          and   0x3b3a, y
$A398  3c3d3e          bit   0x3e3d, x
$A39B  3f4041          bbr3  0x40, 0xa3df
$A39E  42              say
$A39F  4344            tma   #44
$A3A1  4546            eor   0x46
$A3A3  ffffff          bbs7  0xff, 0xa3a5
$A3A6  4a              lsr   a
$A3A7  4b              nop
$A3A8  4c4d4e          jmp   0x4e4d
$A3AB  4f5051          bbr4  0x50, 0xa3ff
$A3AE  5253            eor   (0x53)
$A3B0  54              csl
$A3B1  55ff            eor   0xff, x
$A3B3  ffff59          bbs7  0xff, 0xa40f
$A3B6  4142            eor   (0x42, x)
$A3B8  4344            tma   #44
$A3BA  4561            eor   0x61
$A3BC  62              cla
$A3BD  63              inv63
$A3BE  6465            stz   0x65
$A3C0  3031            bmi   0xa3f3
$A3C2  3233            and   (0x33)
$A3C4  3446            bit   0x46, x
$A3C6  4748            rmb4  0x48
$A3C8  494a            eor   #0x4a
$A3CA  6667            ror   0x67
$A3CC  68              pla
$A3CD  696a            adc   #0x6a
$A3CF  3536            and   0x36, x
$A3D1  3738            rmb3  0x38
$A3D3  394b4c          and   0x4c4b, y
$A3D6  4d4e4f          eor   0x4f4e
$A3D9  6b              nop
$A3DA  6c6d6e          jmp   (0x6e6d)
$A3DD  6f2e2c          bbr6  0x2e, 0xa40c
$A3E0  272d            rmb2  0x2d
$A3E2  3f5051          bbr3  0x50, 0xa436
$A3E5  5253            eor   (0x53)
$A3E7  54              csl
$A3E8  7071            bvs   0xa45b
$A3EA  7273            adc   (0x73)
$A3EC  7421            stz   0x21, x
$A3EE  262f            rol   0x2f
$A3F0  28              plp
$A3F1  2955            and   #0x55
$A3F3  5657            lsr   0x57, x
$A3F5  58              cli
$A3F6  597576          eor   0x7675, y
$A3F9  7778            rmb7  0x78
$A3FB  791a1a          adc   0x1a1a, y
$A3FE  1a              inc   a
$A3FF  1a              inc   a
$A400  1a              inc   a
$A401  5a              phy
$A402  1a              inc   a
$A403  1a              inc   a
$A404  1a              inc   a
$A405  1a              inc   a
$A406  7a              ply
$A407  1a              inc   a
$A408  1a              inc   a
$A409  1a              inc   a
$A40A  1a              inc   a
$A40B  1a              inc   a
$A40C  1a              inc   a
$A40D  1a              inc   a
$A40E  1a              inc   a
$A40F  1a              inc   a
$A410  0a              asl   a
$A411  a8              tay
$A412  b925a4          lda   0xa425, y
$A415  8d9438          sta   0x3894
$A418  9c9538          stz   0x3895
$A41B  b926a4          lda   0xa426, y
$A41E  8d9638          sta   0x3896
$A421  9c9738          stz   0x3897
$A424  60              rts
